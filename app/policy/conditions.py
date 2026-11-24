import re
import zipfile
from pathlib import Path
from typing import Final, Protocol, final

from openpyxl import load_workbook
from openpyxl.utils.exceptions import InvalidFileException
from openpyxl.worksheet.worksheet import Worksheet

from app.domain.numbers import Numbered, Numbers
from app.policy.outcome import Outcome, Result


class Condition(Protocol):
    """Special condition of a policy: its text, where it was found and whether it prevails."""

    def text(self) -> str: ...

    def source(self) -> str: ...

    def prevails(self) -> bool: ...


class Written(Protocol):
    """Lines of the special conditions files of the client, each with the path of its file; an
    empty path means that the file is unknown."""

    def conditions(self) -> tuple[tuple[str, str], ...]: ...


class SpecialConditions(Protocol):
    """Special conditions of a policy looked up by its number and the insurant.

    An empty insurant means that the name is unknown. The reasons of a lookup that found nothing
    are problems of the outcome, never an exception.
    """

    def find(self, number: str, insurant: str) -> Outcome[Condition]: ...


class Compared(Protocol):
    """Text of a cell that can be compared as a column title, a sheet name or a person name."""

    def title(self) -> str: ...

    def name(self) -> str: ...

    def sheet(self) -> str: ...


class Page(Protocol):
    """Sheet of a workbook whose columns are told apart by the title in the first row."""

    def absence(self) -> tuple[str, ...]: ...

    def has(self, title: str) -> bool: ...

    def lines(self) -> range: ...

    def cell(self, line: int, title: str) -> str: ...

    def heading(self, line: int) -> str: ...

    def blank(self, line: int) -> bool: ...


@final
class Found:
    """Special condition with the place it was found in."""

    __slots__ = ("_prevails", "_source", "_text")

    def __init__(self, text: str, source: str, *, prevails: bool) -> None:
        self._text: Final = text
        self._source: Final = source
        self._prevails: Final = prevails

    def text(self) -> str:
        return self._text

    def source(self) -> str:
        return self._source

    def prevails(self) -> bool:
        return self._prevails


@final
class Spelling:
    """Text of a cell compared without case, spaces and quotes."""

    __slots__ = ("_raw",)

    def __init__(self, raw: str) -> None:
        self._raw: Final = raw

    def title(self) -> str:
        return "".join(self._raw.lower().split())

    def name(self) -> str:
        return " ".join(re.sub(r"[«»\"']", "", self._raw).lower().split())

    def sheet(self) -> str:
        return self.title().strip(".,;:!?-–—")


@final
class Shown:
    """Text of a cell value where a date or a datetime is written as DD.MM.YYYY."""

    __slots__ = ("_raw",)

    def __init__(self, raw: object) -> None:
        self._raw: Final = raw

    def text(self) -> str:
        text = str(self._raw or "").strip()
        day = re.fullmatch(r"(\d{4})-(\d{2})-(\d{2})(?: \d{2}:\d{2}:\d{2})?", text)
        return f"{day[3]}.{day[2]}.{day[1]}" if day else text


@final
class Table:
    """Rows of a sheet that exists; the first row holds the titles of the columns."""

    __slots__ = ("_headings", "_rows")

    def __init__(self, rows: tuple[tuple[str, ...], ...], headings: tuple[bool, ...]) -> None:
        self._rows: Final = rows
        self._headings: Final = headings

    def absence(self) -> tuple[str, ...]:
        return ()

    def has(self, title: str) -> bool:
        return self._column(title) >= 0

    def lines(self) -> range:
        return range(1, len(self._rows))

    def cell(self, line: int, title: str) -> str:
        column = self._column(title)
        row = self._rows[line]
        return row[column] if 0 <= column < len(row) else ""

    def heading(self, line: int) -> str:
        return next((cell for cell in self._rows[line] if cell), "") if self._headings[line] else ""

    def blank(self, line: int) -> bool:
        return not any(self._rows[line])

    def _column(self, title: str) -> int:
        return next(
            (
                index
                for index, cell in enumerate(next(iter(self._rows), ()))
                if Spelling(cell).title() == Spelling(title).title()
            ),
            -1,
        )


@final
class Missing:
    """Sheet that the workbook does not have, which is told as the reason."""

    __slots__ = ("_name",)

    def __init__(self, name: str) -> None:
        self._name: Final = name

    def absence(self) -> tuple[str, ...]:
        return (f"в общем файле особых условий нет листа «{self._name}»",)

    def has(self, _title: str) -> bool:
        return False

    def lines(self) -> range:
        return range(0)

    def cell(self, _line: int, _title: str) -> str:
        return ""

    def heading(self, _line: int) -> str:
        return ""

    def blank(self, _line: int) -> bool:
        return True


@final
class Grid:
    """Sheet of a workbook read whole: merged cells are spread over their ranges.

    A row with a single filled cell that is merged over several columns of the row or centered
    across the selection is a heading of a section; the colour of cells is not read.
    """

    __slots__ = ("_sheet",)

    def __init__(self, sheet: Worksheet) -> None:
        self._sheet: Final = sheet

    def table(self) -> Table:
        original = [
            [Shown(cell).text() for cell in row] for row in self._sheet.iter_rows(values_only=True)
        ]
        wide = {
            (area.min_row, area.min_col)
            for area in self._sheet.merged_cells.ranges
            if area.max_col > area.min_col and area.max_row == area.min_row
        }
        return Table(
            self._spread(original),
            tuple(
                len(filled) == 1
                and (
                    (number, filled[0]) in wide
                    or self._sheet.cell(number, filled[0]).alignment.horizontal
                    == "centerContinuous"
                )
                for number, filled in (
                    (number, [column for column, cell in enumerate(row, 1) if cell])
                    for number, row in enumerate(original, 1)
                )
            ),
        )

    def _spread(self, original: list[list[str]]) -> tuple[tuple[str, ...], ...]:
        rows = [list(row) for row in original]
        for area in self._sheet.merged_cells.ranges:
            for line in range(area.min_row, area.max_row + 1):
                for column in range(area.min_col, area.max_col + 1):
                    rows[line - 1][column - 1] = original[area.min_row - 1][area.min_col - 1]
        return tuple(tuple(row) for row in rows)


@final
class GeneralSheet:
    """Sheet of general policies where the row of the policy number holds its special conditions."""

    __slots__ = ("_book", "_numbers", "_page")

    def __init__(self, page: Page, book: str, numbers: Numbers) -> None:
        self._page: Final = page
        self._book: Final = book
        self._numbers: Final = numbers

    def find(self, number: str, _insurant: str) -> Outcome[Condition]:
        if self._page.absence():
            return Result((), self._page.absence())
        if not (self._page.has("№ Генерального полиса") and self._page.has("Особые условия")):
            return Result((), ("на листе «ГП» общего файла нет колонок полиса и особых условий",))
        return Result(
            tuple(
                Found(
                    self._text(line),
                    f"{self._book}, лист «ГП», строка {line + 1}",
                    prevails=False,
                )
                for line in self._page.lines()
                if self._numbers.same(number, self._page.cell(line, "№ Генерального полиса"))
                and self._text(line)
            ),
            (),
        )

    def _text(self, line: int) -> str:
        return "; ".join(
            part
            for part in (
                self._page.cell(line, "Особые условия"),
                *(
                    f"{title}: {self._page.cell(line, title)}"
                    for title in (
                        "Согласование перевозок с БКС",
                        "Воен. / забастов. Риск",
                        "Валюта расчетов",
                    )
                    if self._page.cell(line, title)
                ),
            )
            if part
        )


@final
class DefenseSheet:
    """Sheet of defense clients where the presence of a row is itself the special condition."""

    __slots__ = ("_book", "_numbers", "_page")

    def __init__(self, page: Page, book: str, numbers: Numbers) -> None:
        self._page: Final = page
        self._book: Final = book
        self._numbers: Final = numbers

    def find(self, number: str, insurant: str) -> Outcome[Condition]:
        if self._page.absence():
            return Result((), self._page.absence())
        if not (self._page.has("Договор") or self._page.has("Страхователь")):
            return Result(
                (), ("на листе «ОБОРОННЫЙ» общего файла нет колонок договора и страхователя",)
            )
        return Result(
            tuple(
                Found(
                    self._text(line),
                    f"{self._book}, лист «ОБОРОННЫЙ», строка {line + 1}",
                    prevails=False,
                )
                for line in self._page.lines()
                if not (self._page.blank(line) or self._page.heading(line))
                and self._same(line, number, insurant)
            ),
            (),
        )

    def _text(self, line: int) -> str:
        who = self._page.cell(line, "Страхователь") or self._page.cell(line, "Договор")
        reinsurance = self._page.cell(line, "Перестрахование, при условии:")
        form = self._page.cell(line, "Форма работы")
        until = self._page.cell(line, "Срок действия")
        section = next(
            (
                self._page.heading(back)
                for back in range(line - 1, 0, -1)
                if self._page.heading(back)
            ),
            "",
        )
        return (
            f"Оборонный сегмент{f', раздел «{section}»' if section else ''}: {who}, "
            f"перестрахование при условии «{reinsurance}», форма работы «{form}»"
            f"{f', срок действия до {until}' if until else ''}"
        )

    def _same(self, line: int, number: str, insurant: str) -> bool:
        wanted = Spelling(insurant).name()
        return self._numbers.same(number, self._page.cell(line, "Договор")) or (
            bool(wanted) and Spelling(self._page.cell(line, "Страхователь")).name() == wanted
        )


@final
class Joined:
    """Lookup that asks several lookups in order and keeps all found conditions and reasons."""

    __slots__ = ("_parts",)

    def __init__(self, parts: tuple[SpecialConditions, ...]) -> None:
        self._parts: Final = parts

    def find(self, number: str, insurant: str) -> Outcome[Condition]:
        outcomes = tuple(part.find(number, insurant) for part in self._parts)
        return Result(
            tuple(item for outcome in outcomes for item in outcome.items()),
            tuple(problem for outcome in outcomes for problem in outcome.problems()),
        )


@final
class ClientFile:
    """Lookup over the special conditions files and memos of the client, whose lines prevail on
    conflict; each condition names the file it comes from."""

    __slots__ = ("_package",)

    def __init__(self, package: Written) -> None:
        self._package: Final = package

    def find(self, _number: str, _insurant: str) -> Outcome[Condition]:
        lines = tuple(
            (line.strip(), path) for line, path in self._package.conditions() if line.strip()
        )
        if not lines:
            return Result((), ("файл особых условий клиента не найден или пуст",))
        return Result(
            tuple(
                Found(line, f"файл клиента {path}" if path else "файл клиента", prevails=True)
                for line, path in lines
            ),
            (),
        )


@final
class SharedFile:
    """Lookup over the shared workbook of the insurer, of which only the matching rows are given.

    The sheets are told apart by name and the columns by the title, both without case, spaces and
    punctuation at the edges.
    Numbers are compared as the card of the policy field compares them, ignoring the given
    characters.
    """

    __slots__ = ("_ignore", "_path")

    def __init__(self, path: Path, ignore: tuple[str, ...]) -> None:
        self._path: Final = path
        self._ignore: Final = ignore

    def find(self, number: str, insurant: str) -> Outcome[Condition]:
        if self._path == Path(""):
            return Result((), ("путь к общему файлу особых условий не задан",))
        if not self._path.is_file():
            return Result((), (f"общий файл особых условий {self._path.name} не найден",))
        try:
            pages = self._pages()
        except (InvalidFileException, zipfile.BadZipFile, OSError):
            return Result((), (f"общий файл особых условий {self._path.name} не читается",))
        book = f"общий файл {self._path.name}"
        numbers = Numbered(self._ignore)
        found = Joined(
            (
                GeneralSheet(pages[0], book, numbers),
                DefenseSheet(pages[1], book, numbers),
            )
        ).find(number, insurant)
        if found.items() or found.problems():
            return found
        return Result((), ("в общем файле особых условий нет строк для этого полиса",))

    def _pages(self) -> tuple[Page, Page]:
        workbook = load_workbook(self._path, data_only=True)
        try:
            tables = {
                Spelling(sheet.title).sheet(): Grid(sheet).table() for sheet in workbook.worksheets
            }
        finally:
            workbook.close()
        return (
            tables.get("гп", Missing("ГП")),
            tables.get("оборонный", Missing("ОБОРОННЫЙ")),
        )
