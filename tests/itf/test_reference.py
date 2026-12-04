import random
import uuid
from pathlib import Path

from hamcrest import assert_that, equal_to, greater_than, raises
from openpyxl import Workbook

from app.ingest.xlsx import Xlsx
from app.itf.errors import CardError
from app.itf.reference import AbsentError, Record, Sample, Template


def _book(path: Path, title: str, rows: tuple[tuple[str, ...], ...]) -> Path:
    book = Workbook()
    sheet = book.create_sheet(title)
    for row in rows:
        sheet.append(row)
    book.save(path)
    return path


def _cards(folder: Path, *texts: str) -> Path:
    folder.mkdir()
    for number, text in enumerate(texts):
        (folder / f"card{number}.yaml").write_text(text, encoding="utf-8")
    return folder


def test_reads_every_value_of_the_sheet_with_the_given_title(tmp_path: Path) -> None:
    names = tuple(uuid.uuid4().hex for _ in range(random.randint(2, 6)))
    path = _book(
        tmp_path / "itf.xlsx",
        "Категория груза",
        (
            ("code", "name", "Значение"),
            *((str(code), name, f'{name} "{code}"') for code, name in enumerate(names, start=7)),
        ),
    )
    assert_that(
        tuple(
            entry.text()
            for entry in Template(Xlsx(path), tmp_path).reference("Категория груза").entries()
        ),
        equal_to(tuple(f'{name} "{code}"' for code, name in enumerate(names, start=7))),
        "Template does not read the values of the sheet in their order",
    )


def test_keeps_the_inner_spaces_of_a_value_as_the_sheet_writes_them(tmp_path: Path) -> None:
    path = _book(
        tmp_path / "itf.xlsx",
        "Регионы",
        (("Луганская Народная Республика", "", "9400", ' Луганская Народная Республика  "9400" '),),
    )
    assert_that(
        Template(Xlsx(path), tmp_path).reference("Регионы").entries()[0].text(),
        equal_to('Луганская Народная Республика  "9400"'),
        "Template does not keep the value of the sheet verbatim",
    )


def test_takes_the_value_from_the_last_cell_that_carries_one(tmp_path: Path) -> None:
    path = _book(
        tmp_path / "itf.xlsx",
        "Номенклатура груза",
        (("1", 'Автобусы "1"', "2", "Автомобили и их части", 'Автобусы "2"'),),
    )
    assert_that(
        Template(Xlsx(path), tmp_path).reference("Номенклатура груза").entries()[0].code(),
        equal_to("2"),
        "Template does not take the value from the last cell of the line",
    )


def test_gives_the_precedents_of_the_sheet_with_the_given_title(tmp_path: Path) -> None:
    term = uuid.uuid4().hex
    path = _book(
        tmp_path / "itf.xlsx",
        "Категория груза",
        (("code", "name", "Значение"), ("7", "Обувь", 'Обувь "7"')),
    )
    reference = Template(
        Xlsx(path),
        _cards(
            tmp_path / "cards",
            f'sheet: "Категория груза"\nrule: ""\nexamples:\n  - term: "{term}"\n'
            '    codes: ["7"]\nevidence: []\n',
        ),
    ).reference("Категория груза")
    assert_that(
        tuple(precedent.view(reference.entries()) for precedent in reference.precedents()),
        equal_to(({"формулировка": term, "значения": [{"код": "7", "название": "Обувь"}]},)),
        "Template does not give the precedents of the card of the sheet",
    )


def test_gives_the_rule_of_the_card_of_the_sheet(tmp_path: Path) -> None:
    rule = uuid.uuid4().hex
    path = _book(tmp_path / "itf.xlsx", "Страна", (("Украина", "804", 'Украина "804"'),))
    assert_that(
        Template(
            Xlsx(path),
            _cards(
                tmp_path / "cards",
                'sheet: "Категория груза"\nrule: "другое"\nevidence: []\n',
                f'sheet: "Страна"\nrule: "{rule}"\nevidence: []\n',
            ),
        )
        .reference("Страна")
        .rule(),
        equal_to(rule),
        "Template does not give the rule of the card of the sheet",
    )


def test_fails_on_a_card_that_does_not_fit_the_schema(tmp_path: Path) -> None:
    path = _book(tmp_path / "itf.xlsx", "Страна", (("Украина", "804", 'Украина "804"'),))
    assert_that(
        lambda: Template(
            Xlsx(path),
            _cards(tmp_path / "cards", 'sheet: "Страна"\nrule: ""\nexamples:\n  - codes: [804]\n'),
        ).reference("Страна"),
        raises(CardError, "examples"),
        "Template does not fail on a card that does not fit the schema",
    )


def test_reads_the_card_of_the_cargo_categories_from_the_repository(tmp_path: Path) -> None:
    path = _book(tmp_path / "itf.xlsx", "Категория груза", (("Обувь", "7", 'Обувь "7"'),))
    assert_that(
        len(
            Template(Xlsx(path), Path(__file__).resolve().parents[2] / "cards" / "itf")
            .reference("Категория груза")
            .precedents()
        ),
        greater_than(0),
        "Template does not find the card of the cargo categories in the repository",
    )


def test_shows_a_precedent_without_the_codes_that_the_reference_lacks() -> None:
    term = uuid.uuid4().hex
    assert_that(
        Sample(term, ("7", str(random.randint(1000, 9999)))).view((Record('Обувь "7"'),)),
        equal_to({"формулировка": term, "значения": [{"код": "7", "название": "Обувь"}]}),
        "Sample shows a code that the reference does not have",
    )


def test_names_an_entry_without_its_code() -> None:
    name = f"Изделия {uuid.uuid4().hex}"
    assert_that(
        Record(f'{name}  "{random.randint(1, 999)}"').name(),
        equal_to(name),
        "Record does not name the entry without its code",
    )


def test_fails_when_the_book_has_no_sheet_with_the_given_title(tmp_path: Path) -> None:
    path = _book(tmp_path / "itf.xlsx", "Страна", (("name", "code", "Значения"),))
    assert_that(
        lambda: Template(Xlsx(path), tmp_path).reference("Регионы"),
        raises(AbsentError, "Регионы"),
        "Template does not fail on a missing sheet of the reference",
    )
