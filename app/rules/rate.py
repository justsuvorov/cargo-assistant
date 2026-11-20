import re
from decimal import Decimal
from typing import Final, Protocol, final

_PERCENT = re.compile(
    r"(?<![\d.,])(\d+(?:[.,]\d+)?)\s*(?:%|процент\w*|per\s?cent\b|percent\b)", re.IGNORECASE
)


class Rate(Protocol):
    """Rates that a text states in percent, as fractions of a sum."""

    def fractions(self) -> tuple[Decimal, ...]: ...


@final
class Percent:
    """Rates written as a number and a percent sign or word, such as «0,05%» or «0.05 процента»."""

    __slots__ = ("_text",)

    def __init__(self, text: str) -> None:
        self._text: Final = text

    def fractions(self) -> tuple[Decimal, ...]:
        return tuple(
            Decimal(found.replace(",", ".")) / 100 for found in _PERCENT.findall(self._text)
        )
