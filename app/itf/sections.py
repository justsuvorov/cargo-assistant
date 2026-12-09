import re
from collections import Counter
from datetime import date
from enum import StrEnum
from itertools import chain, pairwise
from typing import Final, Protocol, final

from app.policy.package import Paper
from app.policy.schema.profile import Wording

_PREAMBLE: Final = "Преамбула"
_SIGNATURES: Final = "Подписи сторон"
_NUMBER: Final = re.compile(r"\s*(\d{1,2}(?:\.\d{1,2})*)(\.?)\s+(?=[^\W\d_]|[«\"])")
_SIDES: Final = re.compile(r"\s*страховщик\b.*\bстрахователь\b", re.IGNORECASE)


@final
class _Kind(StrEnum):
    """Role of a numbered line in the policy: the start of a point, an item of a list inside a
    point, a number that breaks the order of points, or plain text."""

    __slots__ = ()

    TEXT = "text"
    HEAD = "head"
    ITEM = "item"
    SKIP = "skip"
    REPEAT = "repeat"
    STRAY = "stray"


class Outline(Protocol):
    """General policy split into points: the wordings of each point under its name, and the
    points whose numbering a person has to check, each with the reason."""

    def wordings(self) -> tuple[tuple[str, Wording], ...]: ...

    def doubts(self) -> tuple[tuple[str, str], ...]: ...


class Divided(Protocol):
    """General policy that is split into points in one pass over its lines."""

    def survey(self) -> Outline: ...


@final
class Outlined:
    """Outline that is already known: wordings of the points and doubts about their numbering."""

    __slots__ = ("_doubts", "_wordings")

    def __init__(
        self, wordings: tuple[tuple[str, Wording], ...], doubts: tuple[tuple[str, str], ...]
    ) -> None:
        self._wordings: Final = wordings
        self._doubts: Final = doubts

    def wordings(self) -> tuple[tuple[str, Wording], ...]:
        return self._wordings

    def doubts(self) -> tuple[tuple[str, str], ...]:
        return self._doubts


@final
class Sections:
    """General policy split into points by code, without a model.

    A point starts at the line that begins with its number; the cells of a table row are joined
    into one line, while every paragraph inside a cell is a line of its own. A number of one
    part needs a dot after it, so that a sum is not taken for a point. Every subpoint is a
    wording of its own, so that an amendment replaces only that subpoint; the first subpoint
    written on the line of its point is cut off. A list numbered from one inside a point is no
    point; its item that could also be the next point stays in the list while that number comes
    later. The preamble is the text before point 1, the signatures are the tail from the line of
    the parties after the last point, empty when the policy has no such line. A repeated,
    skipped or stray number is not guessed at: the points around it go to a person.
    """

    __slots__ = ("_paper",)

    def __init__(self, paper: Paper) -> None:
        self._paper: Final = paper

    def survey(self) -> Outline:
        lines = self._lines()
        marks = self._marks(lines)
        heads = tuple(
            (index, number) for index, number, _, kind in marks if kind in (_Kind.HEAD, _Kind.SKIP)
        )
        if not heads:
            reason = f"{self._paper.reference()}: в тексте нет пункта 1, ГП не делится на пункты"
            return Outlined((), ((_PREAMBLE, reason), (_SIGNATURES, reason)))
        doubts: list[tuple[str, str]] = []
        for _, number, top, kind in marks:
            doubts.extend(self._doubts(number, top, kind))
        return Outlined(self._wordings(lines, heads), tuple(doubts))

    def _wordings(
        self, lines: tuple[str, ...], heads: tuple[tuple[int, tuple[int, ...]], ...]
    ) -> tuple[tuple[str, Wording], ...]:
        tail = next(
            (index for index in range(heads[-1][0] + 1, len(lines)) if _SIDES.match(lines[index])),
            len(lines),
        )
        wordings = [(_PREAMBLE, self._wording("ГП, преамбула", "", lines[: heads[0][0]]))]
        for (start, number), (end, _) in pairwise((*heads, (tail, ()))):
            point = _dotted(number)
            wordings.append(
                (str(number[0]), self._wording(f"ГП п. {point}", point, lines[start:end]))
            )
        wordings.append((_SIGNATURES, self._wording("ГП, подписи сторон", "", lines[tail:])))
        return tuple(wordings)

    def _doubts(
        self, number: tuple[int, ...], top: int, kind: _Kind
    ) -> tuple[tuple[str, str], ...]:
        label = self._paper.reference()
        if kind is _Kind.REPEAT:
            return (
                (
                    str(top),
                    f"{label}: номер пункта {top} повторяется, пункт {top} читает специалист",
                ),
            )
        if kind is _Kind.SKIP:
            reason = (
                f"{label}: после пункта {top} идёт пункт {number[0]}, номер пропущен, "
                f"пункты {top} и {number[0]} читает специалист"
            )
            return ((str(top), reason), (str(number[0]), reason))
        if kind is _Kind.STRAY:
            return (
                (
                    str(top),
                    f"{label}: внутри пункта {top} стоит номер {_dotted(number)}, нумерация "
                    f"сбита, пункт {top} читает специалист",
                ),
            )
        return ()

    def _lines(self) -> tuple[str, ...]:
        return tuple(
            chain.from_iterable(self._cut(line) for line in self._paper.text().splitlines())
        )

    def _cut(self, line: str) -> tuple[str, ...]:
        number = _number(line)
        if not number:
            return (line,)
        head, *rest = re.split(
            rf"\s+(?={re.escape(_dotted((*number, 1)))}\.?\s+(?:[^\W\d_]|[«\"]))", line, maxsplit=1
        )
        if not rest:
            return (head,)
        return (head, *self._cut(rest[0]))

    def _marks(self, lines: tuple[str, ...]) -> tuple[tuple[int, tuple[int, ...], int, _Kind], ...]:
        numbers = tuple(_number(line) for line in lines)
        later = Counter(numbers)
        top, inner = 0, 0
        marks = []
        for index, number in enumerate(numbers):
            later[number] -= 1
            kind = self._kind(number, later, top, inner)
            marks.append((index, number, top, kind))
            if kind in (_Kind.HEAD, _Kind.SKIP):
                top, inner = number[0], 0
            if kind is _Kind.ITEM:
                inner = number[0]
        return tuple(marks)

    def _kind(
        self, number: tuple[int, ...], later: Counter[tuple[int, ...]], top: int, inner: int
    ) -> _Kind:
        if not number or not top:
            return _Kind.HEAD if number == (1,) else _Kind.TEXT
        if len(number) > 1:
            return _Kind.HEAD if number[0] in (top, top + 1) else _Kind.STRAY
        listed = number[0] in (1, inner + 1)
        if number[0] == top + 1:
            return _Kind.ITEM if listed and later[number] > 0 else _Kind.HEAD
        if listed:
            return _Kind.ITEM
        if number[0] > top + 1:
            return _Kind.SKIP
        return _Kind.REPEAT if number[0] == top else _Kind.STRAY

    def _wording(self, source: str, point: str, lines: tuple[str, ...]) -> Wording:
        return Wording(
            source=source,
            point=point,
            effective=date.min,
            text="\n".join(line.strip() for line in lines if line.strip()),
        )


def _number(line: str) -> tuple[int, ...]:
    found = _NUMBER.match(line)
    if not found or not (found[2] or "." in found[1]):
        return ()
    return tuple(int(part) for part in found[1].split("."))


def _dotted(number: tuple[int, ...]) -> str:
    return ".".join(map(str, number))
