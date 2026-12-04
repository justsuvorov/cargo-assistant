import re
from pathlib import Path
from typing import Final, Protocol, final

from app.ingest.book import Book, Line
from app.itf.schema.card import guide


@final
class AbsentError(Exception):
    """Reference that the ITF template book does not hold as a sheet."""

    __slots__ = ()


class Entry(Protocol):
    """Value of an RDM reference as the ITF writes it: the name and the code in quotes."""

    def text(self) -> str: ...

    def name(self) -> str: ...

    def code(self) -> str: ...


class Precedent(Protocol):
    """Term of another contract that specialists already mapped to entries of a reference."""

    def view(self, entries: tuple[Entry, ...]) -> dict[str, object]: ...


class Reference(Protocol):
    """RDM reference of the ITF: the entries that a field may take, in the order of the sheet,
    the rule of mapping the terms of a contract to them and the terms that specialists already
    mapped to them."""

    def entries(self) -> tuple[Entry, ...]: ...

    def rule(self) -> str: ...

    def precedents(self) -> tuple[Precedent, ...]: ...


class Catalog(Protocol):
    """Set of RDM references, each found by the title of its sheet."""

    def reference(self, title: str) -> Reference: ...


@final
class Record:
    """Entry written as «Название "код"», kept verbatim with the spaces inside it."""

    __slots__ = ("_text",)

    def __init__(self, text: str) -> None:
        self._text: Final = text

    def text(self) -> str:
        return self._text

    def name(self) -> str:
        return self._text[:-1].rpartition('"')[0].rstrip()

    def code(self) -> str:
        return self._text[:-1].rpartition('"')[2]


@final
class Sample:
    """Term mapped by specialists to the entries with the given codes; it shows only the entries
    that the reference at hand has, since references of other books may lack some codes."""

    __slots__ = ("_codes", "_term")

    def __init__(self, term: str, codes: tuple[str, ...]) -> None:
        self._term: Final = term
        self._codes: Final = codes

    def view(self, entries: tuple[Entry, ...]) -> dict[str, object]:
        return {
            "формулировка": self._term,
            "значения": [
                {"код": entry.code(), "название": entry.name()}
                for entry in entries
                if entry.code() in self._codes
            ],
        }


@final
class Listing:
    """Reference made of entries, a rule and precedents that are already known."""

    __slots__ = ("_entries", "_precedents", "_rule")

    def __init__(
        self, entries: tuple[Entry, ...], rule: str, precedents: tuple[Precedent, ...]
    ) -> None:
        self._entries: Final = entries
        self._rule: Final = rule
        self._precedents: Final = precedents

    def entries(self) -> tuple[Entry, ...]:
        return self._entries

    def rule(self) -> str:
        return self._rule

    def precedents(self) -> tuple[Precedent, ...]:
        return self._precedents


@final
class Template:
    """ITF template book whose sheets carry the RDM references of its fields, each with the rule
    and the examples of the YAML cards in a folder that name its sheet; a sheet without a card
    has neither."""

    __slots__ = ("_book", "_folder")

    def __init__(self, book: Book, folder: Path) -> None:
        self._book: Final = book
        self._folder: Final = folder

    def reference(self, title: str) -> Reference:
        sheets = tuple(sheet for sheet in self._book.sheets() if sheet.name() == title)
        if not sheets:
            raise AbsentError(f"В книге ИТФ нет листа справочника «{title}»")
        cards = tuple(
            card
            for card in (guide(path) for path in sorted(self._folder.glob("*.yaml")))
            if card.sheet == title
        )
        return Listing(
            tuple(
                Record(values[-1])
                for values in (self._values(line) for line in sheets[0].lines())
                if values
            ),
            "\n\n".join(card.rule for card in cards),
            tuple(
                Sample(example.term, example.codes) for card in cards for example in card.examples
            ),
        )

    def _values(self, line: Line) -> tuple[str, ...]:
        return tuple(
            cell.text()
            for cell in line.cells()
            if re.fullmatch(r'.*\S\s*"[^"\s][^"]*"', cell.text(), re.DOTALL)
        )
