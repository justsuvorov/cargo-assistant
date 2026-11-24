from collections.abc import Mapping
from typing import Final, Protocol, final

from app.domain.remark import Note, Remark

PLACEHOLDERS = (
    "reference",
    "entry",
    "amount",
    "limit",
    "policy_start",
    "policy_end",
    "clause",
)


class Wording(Protocol):
    """Comment templates of a card that turn an outcome and its values into a remark."""

    def remark(self, keys: tuple[str, ...], values: Mapping[str, str]) -> Remark: ...


@final
class Comments:
    """Templates of a card keyed by outcome or status; the first key found gives the text.

    Every placeholder that an outcome does not fill becomes an empty string, and the
    reference value becomes the reference of the remark.
    """

    __slots__ = ("_templates",)

    def __init__(self, templates: Mapping[str, str]) -> None:
        self._templates: Final = templates

    def remark(self, keys: tuple[str, ...], values: Mapping[str, str]) -> Remark:
        template = next((self._templates[key] for key in keys if key in self._templates), "")
        filled = {**dict.fromkeys(PLACEHOLDERS, ""), **values}
        return Note(template.format_map(filled), filled["reference"])


@final
class Prefixed:
    """Templates of a card that look up the keys of an outcome under a mark first, such as
    absent_match for a check made because the profile lacks its clause, and as they are then."""

    __slots__ = ("_mark", "_wording")

    def __init__(self, mark: str, wording: Wording) -> None:
        self._mark: Final = mark
        self._wording: Final = wording

    def remark(self, keys: tuple[str, ...], values: Mapping[str, str]) -> Remark:
        return self._wording.remark((*(f"{self._mark}_{key}" for key in keys), *keys), values)
