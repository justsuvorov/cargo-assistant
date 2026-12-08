import io
import json
from contextlib import redirect_stdout
from datetime import date
from pathlib import Path

from docx import Document
from hamcrest import assert_that, equal_to
from openpyxl import Workbook

from app.ingest.xlsx import Xlsx
from app.itf.__main__ import main, match, terms
from app.itf.reference import Template
from app.llm.fake import FakeModel


def _book(path: Path) -> Path:
    book = Workbook()
    sheet = book.create_sheet("Страна")
    sheet.append(("name", "code", "Значения"))
    sheet.append(("Российская Федерация", "643", 'Российская Федерация "643"'))
    sheet.append(("Украина", "804", 'Украина "804"'))
    book.save(path)
    return path


def test_prints_the_value_state_and_note_of_the_mapped_terms(tmp_path: Path) -> None:
    out = io.StringIO()
    match(
        Template(Xlsx(_book(tmp_path / "itf.xlsx")), tmp_path),
        "Страна",
        ("Российской Федерации",),
        FakeModel({"itf.Страна": json.dumps({"answers": [{"id": 1, "codes": ["643"]}]})}),
        out,
    )
    assert_that(
        json.loads(out.getvalue()),
        equal_to({"value": 'Российская Федерация "643"', "state": "заполнено", "note": ""}),
        "Command does not print the mapping of the terms",
    )


def test_prints_each_point_of_the_policy_with_its_state_and_the_problems(tmp_path: Path) -> None:
    document = Document()
    for line in ("Генеральный полис", "1. Первый пункт", "2. Второй пункт", "2. Повтор"):
        document.add_paragraph(line)
    document.save(str(tmp_path / "ГП.docx"))
    out = io.StringIO()
    terms(tmp_path, date(2025, 7, 1), FakeModel({}), 100_000, out)
    printed = json.loads(out.getvalue())
    assert_that(
        printed,
        equal_to(
            {
                "points": [
                    {
                        "point": "Преамбула",
                        "state": "есть",
                        "source": "ГП, преамбула",
                        "text": "Генеральный полис",
                        "superseded": [],
                    },
                    {
                        "point": "1",
                        "state": "есть",
                        "source": "ГП п. 1",
                        "text": "1. Первый пункт",
                        "superseded": [],
                    },
                    {
                        "point": "2",
                        "state": "требует проверки",
                        "text": "",
                        "reason": "ГП.docx: номер пункта 2 повторяется, пункт 2 читает специалист",
                    },
                    {
                        "point": "Подписи сторон",
                        "state": "нет",
                        "source": "ГП, подписи сторон",
                        "text": "",
                        "superseded": [],
                    },
                ],
                "problems": ["ГП.docx: номер пункта 2 повторяется, пункт 2 читает специалист"],
            }
        ),
        "Command does not print each point of the policy with its state",
    )


def _settings(path: Path) -> Path:
    path.write_text(
        "LLM_API_URL=http://127.0.0.1:9/v1\nLLM_API_KEY=key\nLLM_MODEL=model\n", encoding="utf-8"
    )
    return path


def test_runs_the_terms_command_on_the_policy_folder(tmp_path: Path) -> None:
    (tmp_path / "p").mkdir()
    document = Document()
    for line in ("Генеральный полис", "1. Первый пункт"):
        document.add_paragraph(line)
    document.save(str(tmp_path / "p" / "ГП.docx"))
    out = io.StringIO()
    with redirect_stdout(out):
        code = main(
            [
                "terms",
                str(tmp_path / "p"),
                "--date",
                "2025-07-01",
                "--env",
                str(_settings(tmp_path / ".env")),
            ]
        )
    assert_that(
        (code, [point["point"] for point in json.loads(out.getvalue())["points"]]),
        equal_to((0, ["Преамбула", "1", "Подписи сторон"])),
        "Command terms does not print the points of the policy folder",
    )


def test_fails_the_terms_command_on_a_folder_without_policy(tmp_path: Path) -> None:
    (tmp_path / "p").mkdir()
    assert_that(
        main(
            [
                "terms",
                str(tmp_path / "p"),
                "--date",
                "2025-07-01",
                "--env",
                str(_settings(tmp_path / ".env")),
            ]
        ),
        equal_to(1),
        "Command terms does not fail on a folder without the policy",
    )


def test_fails_the_match_command_on_a_sheet_that_the_book_lacks(tmp_path: Path) -> None:
    assert_that(
        main(
            [
                "match",
                str(_book(tmp_path / "itf.xlsx")),
                "Валюта",
                "рубль",
                "--env",
                str(_settings(tmp_path / ".env")),
            ]
        ),
        equal_to(1),
        "Command match does not fail on a sheet that the book lacks",
    )


def test_refuses_a_command_without_the_model_settings(tmp_path: Path) -> None:
    (tmp_path / ".env").write_text("LLM_PROVIDER=vsk\n", encoding="utf-8")
    assert_that(
        main(["terms", str(tmp_path), "--date", "2025-07-01", "--env", str(tmp_path / ".env")]),
        equal_to(2),
        "Command does not refuse to run without the model settings",
    )
