import io
import json
from pathlib import Path

from hamcrest import assert_that, equal_to
from openpyxl import Workbook

from app.ingest.xlsx import Xlsx
from app.itf.__main__ import match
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
