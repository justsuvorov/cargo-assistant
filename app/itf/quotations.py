import re
from typing import Final, Protocol, final

_OPENING: Final = re.compile(r"^((?:[^\n«]*:)?)[^\S\n]*«", re.MULTILINE)
_MARK: Final = re.compile(r"[«»]")


class Quoted(Protocol):
    """Text of an amendment split into quotations under their directives and the rest."""

    def quotations(self) -> tuple[tuple[str, str], ...]: ...

    def rest(self) -> str: ...


@final
class Quotations:
    """«…» quotations of an amendment, each under its directive: a quotation opens a line or
    follows the colon of its directive and ends at its closing mark or at the directive of the
    next quotation; the directive stands on the same line or on the line above. The rest is the
    text without the quotations."""

    __slots__ = ("_text",)

    def __init__(self, text: str) -> None:
        self._text: Final = text

    def quotations(self) -> tuple[tuple[str, str], ...]:
        return tuple((directive, self._text[start:end]) for directive, start, end in self._spans())

    def rest(self) -> str:
        pieces = []
        position = 0
        for _, start, end in self._spans():
            pieces.append(self._text[position : start - 1])
            position = end
            if self._text.startswith("»", end):
                position += 1
        pieces.append(self._text[position:])
        return "".join(pieces)

    def _spans(self) -> tuple[tuple[str, int, int], ...]:
        spans = []
        position = 0
        while opening := _OPENING.search(self._text, position):
            position = self._closing(opening.end())
            spans.append((self._directive(opening), opening.end(), position))
        return tuple(spans)

    def _closing(self, start: int) -> int:
        depth = 1
        boundary = self._next(start)
        for mark in _MARK.finditer(self._text, start, boundary):
            depth += 1 if mark.group() == "«" else -1
            if not depth:
                return mark.start()
        return boundary

    def _next(self, start: int) -> int:
        opening = _OPENING.search(self._text, start)
        if not opening:
            return len(self._text)
        if opening.group(1):
            return opening.start()
        return max(start, self._text[: opening.start()].rstrip().rfind("\n") + 1)

    def _directive(self, opening: re.Match[str]) -> str:
        if re.search(r"\w", opening.group(1)):
            return opening.group(1)
        for line in reversed(self._text[: opening.start()].splitlines()):
            if line.strip():
                return line
        return ""


class Parted(Protocol):
    """New wording of a point split into the wordings of the point and of its subpoints."""

    def parts(self) -> tuple[tuple[str, str], ...]: ...


@final
class Quotation:
    """Quotation that gives a point a new wording: the text before its first subpoint is the
    wording of the point itself, and every subpoint is a wording of its own from the line its
    number opens to the line of the next subpoint, so that a later amendment replaces only that
    subpoint, as in the policy."""

    __slots__ = ("_point", "_text")

    def __init__(self, point: str, text: str) -> None:
        self._point: Final = point
        self._text: Final = text

    def parts(self) -> tuple[tuple[str, str], ...]:
        subpoint = re.compile(rf"^[^\S\n]*({re.escape(self._point)}(?:\.\d+)+)", re.MULTILINE)
        parts = []
        point = self._point
        position = 0
        for start in subpoint.finditer(self._text):
            parts.append((point, self._text[position : start.start()]))
            point = start.group(1)
            position = start.start()
        parts.append((point, self._text[position:]))
        return tuple(parts)
