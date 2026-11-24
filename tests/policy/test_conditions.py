from datetime import datetime
from pathlib import Path
from time import perf_counter

from hamcrest import assert_that, contains_exactly, equal_to
from openpyxl import Workbook
from openpyxl.styles import Alignment

from app.policy.conditions import ClientFile, Joined, SharedFile


class _Written:
    def __init__(self, lines: tuple[tuple[str, str], ...]) -> None:
        self._lines = lines

    def conditions(self) -> tuple[tuple[str, str], ...]:
        return self._lines


def _book(path: Path, sheets: dict[str, list[list[str]]]) -> Path:
    book = Workbook()
    for name, rows in sheets.items():
        sheet = book.create_sheet(name)
        for row in rows:
            sheet.append(row)
    book.remove(book.worksheets[0])
    book.save(path)
    return path


_GP = [
    ["Наименование Страхователя", "№ Генерального полиса", "ОСОБЫЕ  условия"],
    ["Ромашка", "77 AB 01", "Без франшизы"],
    ["Ромашка", "77AB01", ""],
    ["Лютик", "99 ZZ 02", "Только морем"],
    ["Ромашка", "77ab01", "Курьерский груз исключён"],
]
_DEFENSE = [
    ["Страхователь", "Договор", "Перестрахование, при условии:", "Форма работы"],
    ["ООО «Оборона-1»", "55 DD", "сумма больше лимита", "по согласованию"],
]


def test_finds_conditions_of_policy_by_number_as_the_card_compares_it(tmp_path: Path) -> None:
    found = SharedFile(_book(tmp_path / "a.xlsx", {"ГП": _GP}), ("№",)).find("№ 77AB01", "")
    assert_that(
        [item.text() for item in found.items()],
        contains_exactly("Без франшизы"),
        "SharedFile does not find the conditions by the number without spaces and signs",
    )


def test_names_book_sheet_and_row_as_source(tmp_path: Path) -> None:
    found = SharedFile(_book(tmp_path / "fsc.xlsx", {"ГП": _GP}), ("№",)).find("99ZZ02", "")
    assert_that(
        found.items()[0].source(),
        equal_to("общий файл fsc.xlsx, лист «ГП», строка 4"),
        "SharedFile does not name the file, sheet and row of a condition",
    )


def test_finds_defense_row_by_contract_or_insurant(tmp_path: Path) -> None:
    shared = SharedFile(_book(tmp_path / "a.xlsx", {"оборонный": _DEFENSE}), ("№",))
    assert_that(
        (
            shared.find("55 DD", "").items()[0].text(),
            shared.find("", "ооо оборона-1").items()[0].text(),
            shared.find("00", "Другой").items(),
        ),
        equal_to(
            (
                "Оборонный сегмент: ООО «Оборона-1», перестрахование при условии "
                "«сумма больше лимита», форма работы «по согласованию»",
                "Оборонный сегмент: ООО «Оборона-1», перестрахование при условии "
                "«сумма больше лимита», форма работы «по согласованию»",
                (),
            )
        ),
        "SharedFile does not match the defense sheet by contract or insurant",
    )


def test_reports_absent_file_without_failing(tmp_path: Path) -> None:
    found = SharedFile(tmp_path / "none.xlsx", ("№",)).find("77AB01", "")
    assert_that(
        (found.items(), found.problems()),
        equal_to(((), ("общий файл особых условий none.xlsx не найден",))),
        "SharedFile does not report an absent file as a reason",
    )


def test_reports_not_configured_path() -> None:
    assert_that(
        SharedFile(Path(""), ("№",)).find("77AB01", "").problems(),
        contains_exactly("путь к общему файлу особых условий не задан"),
        "SharedFile does not report an empty path as a reason",
    )


def test_reports_absent_sheets_and_columns(tmp_path: Path) -> None:
    path = _book(tmp_path / "a.xlsx", {"ГП": [["Другое", "Ещё"], ["1", "2"]]})
    found = SharedFile(path, ("№",)).find("77AB01", "Ромашка")
    assert_that(
        (found.items(), len(found.problems())),
        equal_to(((), 2)),
        "SharedFile does not report each absent sheet and column as a reason",
    )


def test_reports_no_rows_for_policy(tmp_path: Path) -> None:
    found = SharedFile(_book(tmp_path / "a.xlsx", {"ГП": _GP, "ОБОРОННЫЙ": _DEFENSE}), ("№",)).find(
        "11XX11", "Нет такого"
    )
    assert_that(
        (found.items(), found.problems()),
        equal_to(((), ("в общем файле особых условий нет строк для этого полиса",))),
        "SharedFile does not report that no row matches the policy",
    )


def test_reports_broken_file_without_failing(tmp_path: Path) -> None:
    (tmp_path / "a.xlsx").write_text("не книга", encoding="utf-8")
    assert_that(
        SharedFile(tmp_path / "a.xlsx", ("№",)).find("77AB01", "").problems(),
        equal_to(("общий файл особых условий a.xlsx не читается",)),
        "SharedFile does not report an unreadable workbook as a reason",
    )


def test_client_file_gives_lines_that_prevail() -> None:
    found = ClientFile(_Written((("Первое", ""), ("  ", ""), ("Второе", "")))).find("77AB01", "")
    assert_that(
        [(item.text(), item.source(), item.prevails()) for item in found.items()],
        contains_exactly(("Первое", "файл клиента", True), ("Второе", "файл клиента", True)),
        "ClientFile does not give the non-blank lines as conditions that prevail",
    )


def test_client_file_without_lines_reports_reason() -> None:
    found = ClientFile(_Written(())).find("77AB01", "")
    assert_that(
        (found.items(), found.problems()),
        equal_to(((), ("файл особых условий клиента не найден или пуст",))),
        "ClientFile does not report a missing file as a reason",
    )


def test_joined_puts_client_conditions_first(tmp_path: Path) -> None:
    shared = SharedFile(_book(tmp_path / "a.xlsx", {"ГП": _GP}), ("№",))
    found = Joined((ClientFile(_Written((("Своё", ""),))), shared)).find("99ZZ02", "")
    assert_that(
        [(item.text(), item.prevails()) for item in found.items()],
        contains_exactly(("Своё", True), ("Только морем", False)),
        "Joined does not put the conditions of the client before the shared ones",
    )


def test_joined_keeps_problems_of_every_part(tmp_path: Path) -> None:
    found = Joined((ClientFile(_Written(())), SharedFile(tmp_path / "x.xlsx", ("№",)))).find(
        "1", ""
    )
    assert_that(
        (found.items(), found.problems()),
        equal_to(
            (
                (),
                (
                    "файл особых условий клиента не найден или пуст",
                    "общий файл особых условий x.xlsx не найден",
                ),
            )
        ),
        "Joined does not keep the reasons of every part",
    )


def test_does_not_give_whole_workbook(tmp_path: Path) -> None:
    rows = [_GP[0]] + [[f"Клиент {n}", f"N{n}", f"Условие {n}"] for n in range(300)]
    found = SharedFile(_book(tmp_path / "a.xlsx", {"ГП": rows}), ("№",)).find("N7", "")
    assert_that(
        [item.text() for item in found.items()],
        equal_to(["Условие 7"]),
        "SharedFile does not give only the row of the policy and not the whole workbook",
    )


def test_finds_sheets_by_name_without_case_spaces_and_edge_punctuation(tmp_path: Path) -> None:
    path = _book(tmp_path / "a.xlsx", {" гп ": _GP, "Оборонный.": _DEFENSE})
    shared = SharedFile(path, ("№",))
    assert_that(
        (len(shared.find("99ZZ02", "").items()), len(shared.find("55 DD", "").items())),
        equal_to((1, 1)),
        "SharedFile does not find the sheets named with other case, spaces or a trailing dot",
    )


def test_spreads_merged_insurant_over_all_rows_of_its_range(tmp_path: Path) -> None:
    path = tmp_path / "a.xlsx"
    book = Workbook()
    book.remove(book.worksheets[0])
    sheet = book.create_sheet()
    sheet.title = "ОБОРОННЫЙ."
    sheet.append(["Страхователь", "Перестрахование, при условии:", "Договор", "Форма работы"])
    sheet.append(["Другой", "один", "", "x"])
    sheet.append(["Ромашка", "первое", "", "прямая"])
    sheet.append([None, "второе", "", "прямая"])
    sheet.merge_cells("A3:A4")
    book.save(path)
    found = SharedFile(path, ("№",)).find("", "Ромашка")
    assert_that(
        [item.source().rsplit(", ", 1)[1] for item in found.items()],
        equal_to(["строка 3", "строка 4"]),
        "SharedFile does not relate the merged insurant to every row of its range",
    )


def test_names_section_of_defense_row_and_skips_headings_and_blanks(tmp_path: Path) -> None:
    path = tmp_path / "a.xlsx"
    book = Workbook()
    book.remove(book.worksheets[0])
    sheet = book.create_sheet()
    sheet.title = "ОБОРОННЫЙ."
    sheet.append(
        ["Страхователь", "Перестрахование, при условии:", "Договор", "Срок", "Форма работы"]
    )
    sheet.append(["Ромашка", "до лимита", "", "", "прямая"])
    sheet.append([])
    sheet.append(["НЕ РАБОТАЮТ"])
    sheet.merge_cells("A4:E4")
    sheet.append(["Лютик", "никогда", "", "", "нет"])
    book.save(path)
    shared = SharedFile(path, ("№",))
    assert_that(
        (
            shared.find("", "Ромашка").items()[0].text(),
            shared.find("", "Лютик").items()[0].text(),
            shared.find("", "не работают").items(),
        ),
        equal_to(
            (
                "Оборонный сегмент: Ромашка, перестрахование при условии «до лимита», "
                "форма работы «прямая»",
                "Оборонный сегмент, раздел «НЕ РАБОТАЮТ»: Лютик, перестрахование при условии "
                "«никогда», форма работы «нет»",
                (),
            )
        ),
        "SharedFile does not name the section or does not skip headings and blank rows",
    )


def test_adds_validity_of_defense_row_from_date_and_text_even_when_expired(tmp_path: Path) -> None:
    path = tmp_path / "a.xlsx"
    book = Workbook()
    book.remove(book.worksheets[0])
    sheet = book.create_sheet()
    sheet.title = "ОБОРОННЫЙ"
    sheet.append(["Страхователь", "Перестрахование, при условии:", "Срок действия", "Форма работы"])
    sheet.append(["Ромашка", "а", datetime(2020, 3, 5), "п"])
    sheet.append(["Лютик", "б", "до конца года", "п"])
    book.save(path)
    shared = SharedFile(path, ("№",))
    assert_that(
        (
            shared.find("", "Ромашка").items()[0].text().endswith(", срок действия до 05.03.2020"),
            shared.find("", "Лютик").items()[0].text().endswith(", срок действия до до конца года"),
        ),
        equal_to((True, True)),
        "SharedFile does not add the validity of a defense row, date or text",
    )


def test_adds_columns_of_general_sheet_and_finds_row_with_only_them(tmp_path: Path) -> None:
    rows = [
        [
            "№ Генерального полиса",
            "Особые условия",
            "Согласование перевозок с БКС",
            "Воен. / забастов. Риск",
            "Валюта расчетов",
        ],
        ["N1", "Условие", "нужно", "", "EUR"],
        ["N2", "", "", "покрыт", ""],
        ["N3", "", "", "", ""],
    ]
    shared = SharedFile(_book(tmp_path / "a.xlsx", {"ГП": rows}), ("№",))
    assert_that(
        (
            shared.find("N1", "").items()[0].text(),
            shared.find("N2", "").items()[0].text(),
            shared.find("N3", "").items(),
        ),
        equal_to(
            (
                "Условие; Согласование перевозок с БКС: нужно; Валюта расчетов: EUR",
                "Воен. / забастов. Риск: покрыт",
                (),
            )
        ),
        "SharedFile does not add the extra columns of the general sheet to the condition",
    )


def test_reads_large_workbook_within_three_seconds(tmp_path: Path) -> None:
    head = ["№ Генерального полиса", "Особые условия"] + [f"К{n}" for n in range(22)]
    rows = [head] + [[f"N{n}", f"У{n}"] + ["т"] * 22 for n in range(3000)]
    shared = SharedFile(_book(tmp_path / "a.xlsx", {"ГП": rows}), ("№",))
    spans = []
    for _ in range(3):
        started = perf_counter()
        found = shared.find("N2999", "")
        spans.append(perf_counter() - started)
    assert_that(
        (len(found.items()), min(spans) < 3),
        equal_to((1, True)),
        "SharedFile does not read a workbook of 3000 rows and 24 columns within three seconds",
    )


def test_finds_row_with_only_insurant_in_section_and_centered_heading(tmp_path: Path) -> None:
    path = tmp_path / "a.xlsx"
    book = Workbook()
    book.remove(book.worksheets[0])
    sheet = book.create_sheet("ОБОРОННЫЙ.")
    sheet.append(["Страхователь", "Перестрахование, при условии:", "Договор", "Срок", "Форма"])
    sheet.append(["НЕ РАБОТАЮТ"])
    sheet["A2"].alignment = Alignment(horizontal="centerContinuous")
    sheet.append(["Ромашка"])
    book.save(path)
    shared = SharedFile(path, ("№",))
    assert_that(
        (
            shared.find("", "Ромашка")
            .items()[0]
            .text()
            .startswith("Оборонный сегмент, раздел «НЕ РАБОТАЮТ»: Ромашка"),
            shared.find("", "не работают").items(),
        ),
        equal_to((True, ())),
        "SharedFile does not find a row with only the insurant or does not see a centered heading",
    )


def test_client_file_names_the_file_of_each_line() -> None:
    found = ClientFile(
        _Written((("Первое", "Особые условия/u.docx"), ("Второе", "Прочее/Памятка.docx")))
    ).find("77AB01", "")
    assert_that(
        [item.source() for item in found.items()],
        contains_exactly("файл клиента Особые условия/u.docx", "файл клиента Прочее/Памятка.docx"),
        "ClientFile does not name the file that each line comes from",
    )
