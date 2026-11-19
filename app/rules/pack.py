from typing import Final, Protocol, final

from app.domain.declaration import Declaration
from app.domain.policy import Policy
from app.domain.semantics import Question, Semantics
from app.domain.verdict import Verdict
from app.rules.probe import Probe
from app.rules.rows import Check, Rowwise
from app.rules.wording import Wording


class Lane(Protocol):
    """Check of the field of one card, built for the semantic judge it should ask."""

    def check(self, semantics: Semantics) -> Check: ...


@final
class Column:
    """Lane that probes its field in every shipment and words the verdicts by its card."""

    __slots__ = ("_key", "_probe", "_wording")

    def __init__(self, key: str, probe: Probe, wording: Wording) -> None:
        self._key: Final = key
        self._probe: Final = probe
        self._wording: Final = wording

    def check(self, semantics: Semantics) -> Check:
        return Rowwise(self._key, self._probe, self._wording, semantics)


class Hearing(Semantics, Protocol):
    """Semantic judge that keeps the questions it was asked."""

    def questions(self) -> tuple[Question, ...]: ...


@final
class Heard:
    """Semantic judge that only keeps the questions it was asked and answers none of them."""

    __slots__ = ("_questions",)

    def __init__(self) -> None:
        self._questions: Final[list[Question]] = []

    def verdicts(self, questions: tuple[Question, ...]) -> tuple[Verdict, ...]:
        self._questions.extend(questions)
        return ()

    def questions(self) -> tuple[Question, ...]:
        return tuple(self._questions)


@final
class Told:
    """Semantic judge that gives the verdicts already received to the places it is asked about."""

    __slots__ = ("_verdicts",)

    def __init__(self, verdicts: tuple[Verdict, ...]) -> None:
        self._verdicts: Final = verdicts

    def verdicts(self, questions: tuple[Question, ...]) -> tuple[Verdict, ...]:
        return tuple(
            verdict
            for verdict in self._verdicts
            if any(verdict.place().same(question.place()) for question in questions)
        )


@final
class Gathered:
    """Check of the cards of one semantic pack: the questions of all their fields in a
    declaration go to the semantic judge in one batch, so the pack costs one call however
    many cards and rows it has; each field keeps its own questions, verdicts and wording.

    The verdicts of the last declaration are kept, so every card of the pack takes its own
    from them without asking the judge again.
    """

    __slots__ = ("_kept", "_lanes", "_semantics")

    def __init__(self, lanes: tuple[Lane, ...], semantics: Semantics) -> None:
        self._lanes: Final = lanes
        self._semantics: Final = semantics
        self._kept: Final[list[tuple[Declaration, Policy, tuple[Verdict, ...]]]] = []

    def verdicts(self, declaration: Declaration, policy: Policy) -> tuple[Verdict, ...]:
        if not any(seen is declaration and held is policy for seen, held, _ in self._kept):
            self._kept[:] = [(declaration, policy, self._fresh(declaration, policy))]
        return self._kept[0][2]

    def _fresh(self, declaration: Declaration, policy: Policy) -> tuple[Verdict, ...]:
        heard = Heard()
        for lane in self._lanes:
            lane.check(heard).verdicts(declaration, policy)
        told = Told(self._semantics.verdicts(heard.questions()) if heard.questions() else ())
        return tuple(
            verdict
            for lane in self._lanes
            for verdict in lane.check(told).verdicts(declaration, policy)
        )


@final
class Share:
    """Check of one card of a pack: the verdicts of its own field among those of the pack."""

    __slots__ = ("_key", "_pack")

    def __init__(self, key: str, pack: Check) -> None:
        self._key: Final = key
        self._pack: Final = pack

    def verdicts(self, declaration: Declaration, policy: Policy) -> tuple[Verdict, ...]:
        return tuple(
            verdict
            for verdict in self._pack.verdicts(declaration, policy)
            if verdict.place().field() == self._key
        )
