from typing import Final, final

from app.policy.outcome import Outcome, Result
from app.policy.package import Amendment

_MARK = "перевозчики"


@final
class Carriers:
    """Step that picks the list of carriers: from the amendment named after carriers, if any.

    The last amendment by number whose file or folder name has the word "перевозчики" gives
    the list, one entry per non-blank line of its text. Without such an amendment the list of
    the folder of carriers is kept as it was read.
    """

    __slots__ = ("_amendments", "_folder")

    def __init__(self, amendments: tuple[Amendment, ...], folder: Outcome[str]) -> None:
        self._amendments: Final = amendments
        self._folder: Final = folder

    def survey(self) -> Outcome[str]:
        named = sorted(
            (item for item in self._amendments if _MARK in item.reference().casefold()),
            key=lambda item: item.number(),
        )
        return (
            Result(
                tuple(line.strip() for line in named[-1].text().splitlines() if line.strip()),
                self._folder.problems(),
            )
            if named
            else self._folder
        )
