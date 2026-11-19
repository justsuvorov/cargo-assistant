from concurrent.futures import ThreadPoolExecutor
from typing import Final, Protocol, final

from app.core.journal import Journal
from app.domain.reason import Cause
from app.domain.remark import Note
from app.domain.semantics import Question
from app.domain.status import Match, Mismatch, Review, Status
from app.domain.verdict import Ruling, Verdict
from app.llm.errors import MalformedError, TruncatedError, UnavailableError
from app.llm.model import Model
from app.llm.schema.judgement import Judgement, Judgements
from app.semantic.brief import Brief

_STATUSES: dict[str, Status] = {"match": Match(), "mismatch": Mismatch(), "review": Review()}


def _identity(question: Question) -> tuple[str, ...]:
    return (
        question.place().field(),
        " ".join(question.value().split()).casefold(),
        question.clause().text(),
        question.clause().reference(),
        question.rule(),
    )


def _failure(question: Question, code: str, comment: str) -> Verdict:
    return Ruling(
        question.place(), Review(), Cause(code, "llm"), Note(comment, question.clause().reference())
    )


class Pack(Protocol):
    """Distinct questions of one batch that go to the model in one call."""

    def verdicts(self) -> tuple[Verdict, ...]: ...


@final
class Errand:
    """Pack asked in one call to the model: an answer is placed at the question with its
    number under the code of the field of that question, a question without an answer and a
    failed call give review with their own code; the call is named by the fields it asks
    about and is written to the journal with them, its number of questions and outcome."""

    __slots__ = ("_brief", "_journal", "_model", "_questions")

    def __init__(
        self, model: Model, journal: Journal, questions: tuple[Question, ...], brief: Brief
    ) -> None:
        self._model: Final = model
        self._journal: Final = journal
        self._questions: Final = questions
        self._brief: Final = brief

    def verdicts(self) -> tuple[Verdict, ...]:
        fields = "+".join(dict.fromkeys(question.place().field() for question in self._questions))
        try:
            judgements = self._model.answer(
                f"semantic.{fields}", self._brief.messages(self._questions), Judgements
            )
        except MalformedError:
            return self._failed(
                fields, "llm.invalid_json", "ответ модели не прошёл проверку по схеме"
            )
        except TruncatedError:
            return self._failed(fields, "llm.truncated", "ответ модели обрезан по пределу длины")
        except UnavailableError:
            return self._failed(fields, "llm.unavailable", "модель не ответила")
        return self._placed(fields, judgements)

    def _failed(self, fields: str, code: str, comment: str) -> tuple[Verdict, ...]:
        self._note(fields, code, len(self._questions))
        return tuple(
            _failure(question, code, f"Смысловая проверка не выполнена: {comment}")
            for question in self._questions
        )

    def _placed(self, fields: str, judgements: Judgements) -> tuple[Verdict, ...]:
        found: dict[int, Judgement] = {}
        for judgement in judgements.answers:
            found.setdefault(judgement.id, judgement)
        verdicts = tuple(
            Ruling(
                question.place(),
                _STATUSES[found[index].status],
                Cause(f"{question.place().field()}.{found[index].status}", "llm"),
                Note(found[index].comment, question.clause().reference()),
            )
            if index in found
            else _failure(question, "llm.unanswered", "Модель не дала ответа по этому значению")
            for index, question in enumerate(self._questions, start=1)
        )
        self._note(
            fields,
            "success",
            sum(1 for index in range(1, len(self._questions) + 1) if index not in found),
        )
        return verdicts

    def _note(self, fields: str, outcome: str, dropped: int) -> None:
        self._journal.info(
            f"Смысловая проверка полей {fields}: вопросов {len(self._questions)}, "
            f"исход {outcome}, без ответа {dropped}",
            0,
            0,
        )


@final
class Bench:
    """Semantic judge on the model gateway: one batch of questions, such as those of one card or
    of one semantic pack of cards, is one task for the model; the same value of the same field
    with the same clause and rule is asked once and its answer goes to every place; the
    distinct values of a batch go in at most the given number of packs of the given size, so
    the number of calls per declaration does not grow with its rows, and values beyond them
    need a person; the packs are asked in parallel under the semaphore of the model."""

    __slots__ = ("_brief", "_journal", "_limits", "_model")

    def __init__(
        self, model: Model, journal: Journal, packs: int, size: int, notes: tuple[str, ...] = ()
    ) -> None:
        self._model: Final = model
        self._journal: Final = journal
        self._limits: Final = (packs, size)
        self._brief: Final = Brief(notes)

    def verdicts(self, questions: tuple[Question, ...]) -> tuple[Verdict, ...]:
        first: dict[tuple[str, ...], Question] = {}
        for question in questions:
            first.setdefault(_identity(question), question)
        asked = tuple(first.values())
        packs = tuple(
            asked[start : start + self._limits[1]]
            for start in range(
                0, min(len(asked), self._limits[0] * self._limits[1]), self._limits[1]
            )
        )
        with ThreadPoolExecutor(max_workers=max(1, len(packs))) as pool:
            answered = {
                _identity(question): verdict
                for pack, judged in zip(
                    packs,
                    pool.map(
                        lambda pack: Errand(
                            self._model, self._journal, pack, self._brief
                        ).verdicts(),
                        packs,
                    ),
                    strict=True,
                )
                for question, verdict in zip(pack, judged, strict=True)
            }
        return tuple(self._placed(question, answered) for question in questions)

    def _placed(self, question: Question, answered: dict[tuple[str, ...], Verdict]) -> Verdict:
        verdict = answered.get(
            _identity(question),
            _failure(
                question,
                "llm.overflow",
                "Смысловая проверка не выполнена: в декларации больше различных значений поля, "
                "чем помещается в отведённые запросы к модели",
            ),
        )
        return Ruling(question.place(), verdict.status(), verdict.reason(), verdict.remark())
