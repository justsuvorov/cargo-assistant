import json
from typing import Final, Protocol, final

from app.core.journal import Journal
from app.itf.reference import Entry, Reference
from app.itf.schema.choice import Choices
from app.llm.errors import MalformedError, TruncatedError, UnavailableError
from app.llm.messages import System, User
from app.llm.model import Model

_TASK = """Ты помогаешь специалисту страховой компании заполнить индивидуальный тариф
(ИТФ) по генеральному полису страхования грузов. Поле ИТФ принимает только значения
справочника RDM.

Тебе дан JSON с тремя списками:
- «справочник» — все значения справочника этого поля: код и название;
- «формулировки» — формулировки договора: id и текст;
- «примеры» — как специалисты сопоставили с этим справочником формулировки других договоров.

Примеры показывают, какие значения специалисты считают покрытыми формулировкой. Похожую
формулировку сопоставляй так же, как в примере, а новую — по тем же принципам. Пустой список
значений в примере значит, что формулировка слишком общая и специалист уточняет её у клиента.

Для каждой формулировки выбери коды значений справочника, которые она покрывает по смыслу.
Формулировка может покрывать несколько значений: перечисление — значение для каждой части.
В договоре название может стоять в другом падеже или числе, быть сокращённым или сказанным
другими словами: «по территории Российской Федерации» — это значение «Российская Федерация»."""

_ANSWER = """Выбирай только коды из «справочника», не придумывай своих.
Если подходящего значения нет или по формулировке нельзя понять, о чём она, верни пустой
список: такую формулировку проверит специалист.

Ответь одним JSON-объектом: в «answers» по одному элементу на каждый id из «формулировок»:
id и codes — список кодов справочника."""


def _loose(text: str) -> str:
    return " ".join(text.translate(str.maketrans("", "", "\"'«»“”„`")).casefold().split())


class State(Protocol):
    """Status of an ITF field after its terms are mapped to the reference."""

    def text(self) -> str: ...


class Mapping(Protocol):
    """ITF field filled from the reference: the value of its cell, its status and the note
    to the cell that names the terms of the contract left without an entry."""

    def value(self) -> str: ...

    def state(self) -> State: ...

    def note(self) -> str: ...


class Matching(Protocol):
    """Mapping of the terms of the contract for one field to the entries of its reference."""

    def mapping(self, terms: tuple[str, ...]) -> Mapping: ...


@final
class Filled:
    """Field whose every term maps to entries of the reference."""

    __slots__ = ()

    def text(self) -> str:
        return "заполнено"


@final
class Unfound:
    """Field for which the documents give no term."""

    __slots__ = ()

    def text(self) -> str:
        return "не найдено"


@final
class Unmapped:
    """Field whose terms map to no entry of the reference, so its cell stays empty."""

    __slots__ = ()

    def text(self) -> str:
        return "требует сопоставления"


@final
class Doubtful:
    """Field filled with the entries of some terms while other terms map to nothing."""

    __slots__ = ()

    def text(self) -> str:
        return "требует проверки"


@final
class Mapped:
    """Field that writes each found entry once, in the order of the terms, and names in its
    note every term left without an entry and the reason that the model gave none."""

    __slots__ = ("_entries", "_reason", "_strays")

    def __init__(self, entries: tuple[Entry, ...], strays: tuple[str, ...], reason: str) -> None:
        self._entries: Final = entries
        self._strays: Final = strays
        self._reason: Final = reason

    def value(self) -> str:
        return "; ".join(dict.fromkeys(entry.text() for entry in self._entries))

    def state(self) -> State:
        if not self._strays:
            return Filled() if self._entries else Unfound()
        return Doubtful() if self._entries else Unmapped()

    def note(self) -> str:
        if not self._strays:
            return ""
        return (
            f"{self.state().text()}: не сопоставлено со справочником — "
            + ", ".join(f"«{stray}»" for stray in self._strays)
            + (f"; {self._reason}" if self._reason else "")
        )


@final
class Correspondence:
    """Matching where code maps the terms that name an entry and the model maps the rest of
    the field in one call."""

    __slots__ = ("_journal", "_model", "_purpose", "_reference")

    def __init__(self, reference: Reference, model: Model, journal: Journal, purpose: str) -> None:
        self._reference: Final = reference
        self._model: Final = model
        self._journal: Final = journal
        self._purpose: Final = purpose

    def mapping(self, terms: tuple[str, ...]) -> Mapping:
        found = {
            part: self._found(part)
            for part in dict.fromkeys(
                part.strip() for term in terms for part in term.split(";") if part.strip()
            )
        }
        rest = tuple(term for term, entries in found.items() if not entries)
        chosen, reason = self._chosen(rest) if rest else ({}, "")
        return Mapped(
            tuple(entry for term in found for entry in found[term] or chosen.get(term, ())),
            tuple(term for term in rest if not chosen.get(term)),
            reason,
        )

    def _found(self, term: str) -> tuple[Entry, ...]:
        exact = tuple(entry for entry in self._reference.entries() if entry.name() == term.strip())
        loose = tuple(
            entry for entry in self._reference.entries() if _loose(entry.name()) == _loose(term)
        )
        return next((entries for entries in (exact, loose) if len(entries) == 1), ())

    def _chosen(self, terms: tuple[str, ...]) -> tuple[dict[str, tuple[Entry, ...]], str]:
        try:
            choices = self._model.answer(
                f"itf.{self._purpose}",
                (
                    System(
                        "\n\n".join(
                            part for part in (_TASK, self._reference.rule(), _ANSWER) if part
                        )
                    ),
                    User(
                        json.dumps(
                            {
                                "справочник": [
                                    {"код": entry.code(), "название": entry.name()}
                                    for entry in self._reference.entries()
                                ],
                                "формулировки": [
                                    {"id": index, "текст": term}
                                    for index, term in enumerate(terms, start=1)
                                ],
                                "примеры": [
                                    precedent.view(self._reference.entries())
                                    for precedent in self._reference.precedents()
                                ],
                            },
                            ensure_ascii=False,
                        )
                    ),
                ),
                Choices,
            )
        except MalformedError:
            return self._failed(terms, "ответ модели не прошёл проверку по схеме")
        except TruncatedError:
            return self._failed(terms, "ответ модели обрезан по пределу длины")
        except UnavailableError:
            return self._failed(terms, "модель не ответила")
        return self._placed(terms, choices), ""

    def _placed(self, terms: tuple[str, ...], choices: Choices) -> dict[str, tuple[Entry, ...]]:
        codes = {entry.code(): entry for entry in self._reference.entries()}
        answered: dict[int, list[str]] = {}
        for choice in choices.answers:
            answered.setdefault(choice.id, choice.codes)
        placed = {
            term: tuple(codes[code] for code in answered.get(index, []))
            for index, term in enumerate(terms, start=1)
            if set(answered.get(index, [])) <= codes.keys()
        }
        self._journal.info(
            f"Сопоставление со справочником {self._purpose}: формулировок {len(terms)}, "
            f"сопоставлено {sum(1 for entries in placed.values() if entries)}, "
            f"с кодом вне справочника {len(terms) - len(placed)}",
            0,
            0,
        )
        return placed

    def _failed(
        self, terms: tuple[str, ...], reason: str
    ) -> tuple[dict[str, tuple[Entry, ...]], str]:
        self._journal.warning(
            f"Сопоставление со справочником {self._purpose} не выполнено: {reason}, "
            f"формулировок {len(terms)}",
            0,
            0,
        )
        return {}, reason
