import re
from typing import Final, Protocol, final

from app.itf.quotations import Quotation, Quotations
from app.itf.revisions import Findings
from app.itf.schema.change import Change

_TYPICAL: Final = re.compile(
    r"\s*(?:\d+(?:\.\d+)*\.\s*)?(?:Пункт|Подпункт)\s+(\d+(?:\.\d+)*)\.?(?:\s*\(\D*)?\s+Полиса\s+"
    r"(?:принять|изложить)\s+в\s+(?:следующей|новой)\s+редакции\s*:\s*\.?\s*"
)
_DIRECTIVE: Final = re.compile(
    r"пункт\w*\s*№?\s*\d|\bп\.\s*\d|дополни(?:ть|ться)\b|дополня|дополнен|"
    r"исключ(?:ить|ает|ают|[её]н[аоы]?\b)|излож|замен|измен(?:ить|яет|яют)|утрат|редакци",
    re.IGNORECASE,
)


class Parsed(Findings, Protocol):
    """Findings that code reads from an amendment; they cover it only when code knows every
    change of the policy that the amendment makes."""

    def covers(self) -> bool: ...


@final
class Typical:
    """Changes that code reads from an amendment in the typical form, without the model: each
    directive «Пункт N (…) Полиса принять в следующей редакции:» gives point N the text of the
    quotation under it before the first subpoint, empty when the quotation opens with a
    subpoint, so that the old subpoints give way all the same, and each subpoint N.k the text
    from the line its number opens to the line of the next one. The changes cover the amendment
    only when every directive in it is typical, names a point of its own and has a quotation,
    and no other line outside the quotations names a point or speaks of a
    change of a wording; otherwise the amendment goes to the model whole. A prolongation of
    other amendments changes no point of the policy, so code passes it over as the model does."""

    __slots__ = ("_text",)

    def __init__(self, text: str) -> None:
        self._text: Final = text

    def changes(self) -> tuple[Change, ...]:
        changes = []
        for point, quotation in self._typical():
            for subpoint, part in Quotation(point, quotation).parts():
                changes.append(Change(point=subpoint, action="wording", text=part.strip()))
        return tuple(changes)

    def problems(self) -> tuple[str, ...]:
        return ()

    def doubts(self) -> tuple[tuple[str, str], ...]:
        return ()

    def covers(self) -> bool:
        quotations = Quotations(self._text)
        directives = tuple(
            line for line in quotations.rest().splitlines() if _DIRECTIVE.search(line)
        )
        points = tuple(point for point, _ in self._typical())
        return (
            bool(points)
            and len(points) == len(quotations.quotations()) == len(directives)
            and len(set(points)) == len(points)
            and all(_TYPICAL.fullmatch(line) for line in directives)
        )

    def _typical(self) -> tuple[tuple[str, str], ...]:
        typical = []
        for directive, quotation in Quotations(self._text).quotations():
            if form := _TYPICAL.fullmatch(directive):
                typical.append((form.group(1), quotation))
        return tuple(typical)
