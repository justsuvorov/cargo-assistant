from pathlib import Path
from typing import Final, final

from pypdf import PdfReader

from app.domain.errors import UnreadableError
from app.ingest.book import Page, Series, Sheet, Written

_MINIMUM: Final = 20


@final
class Pdf:
    """Book read from the text layer of a pdf file as one sheet: every text line is a row.

    A pdf with no text layer, or with too little text to be a document, is a scan. It is refused
    with the name of the file and is not recognized: the expert has to supply a readable copy.
    """

    __slots__ = ("_path",)

    def __init__(self, path: Path) -> None:
        self._path: Final = path

    def sheets(self) -> tuple[Sheet, ...]:
        lines = tuple(
            line.strip()
            for page in PdfReader(str(self._path)).pages
            for line in (page.extract_text() or "").splitlines()
            if line.strip()
        )
        if sum(len(line.replace(" ", "")) for line in lines) < _MINIMUM:
            raise UnreadableError(
                f"{self._path.name}: PDF без текстового слоя, документ не прочитан"
            )
        return (
            Page(
                "document",
                tuple(Series(number, (Written(0, line),)) for number, line in enumerate(lines, 1)),
            ),
        )
