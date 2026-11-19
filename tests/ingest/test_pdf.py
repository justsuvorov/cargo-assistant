import random
import string
from pathlib import Path

from hamcrest import assert_that, contains_exactly, equal_to, raises

from app.domain.errors import UnreadableError
from app.ingest.pdf import Pdf
from app.ingest.source import Source


def _word() -> str:
    return "".join(random.choices(string.ascii_lowercase, k=12))


def _pdf(path: Path, *pages: tuple[str, ...]) -> None:
    chars = sorted({char for page in pages for line in page for char in line})
    code = {char: index for index, char in enumerate(chars, start=1)}
    mapping = "\n".join(f"<{code[char]:02X}> <{ord(char):04X}>" for char in chars)
    cmap = (
        "/CIDInit /ProcSet findresource begin 12 dict begin begincmap\n"
        "1 begincodespacerange <00> <FF> endcodespacerange\n"
        f"{len(chars)} beginbfchar\n{mapping}\nendbfchar\n"
        "endcmap CMapName currentdict /CMap defineresource pop end end"
    )
    count = len(pages)
    bodies = {1: "<< /Type /Catalog /Pages 2 0 R >>"}
    kids = " ".join(f"{3 + 2 * number} 0 R" for number in range(count))
    bodies[2] = f"<< /Type /Pages /Count {count} /Kids [{kids}] >>"
    for number, page in enumerate(pages):
        shown = "".join(
            "<" + "".join(f"{code[char]:02X}" for char in line) + "> Tj T*\n" for line in page
        )
        stream = f"BT /F1 12 Tf 14 TL 50 800 Td\n{shown}ET" if page else ""
        bodies[3 + 2 * number] = (
            f"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 595 842] /Contents {4 + 2 * number} 0 R"
            f" /Resources << /Font << /F1 {3 + 2 * count} 0 R >> >> >>"
        )
        bodies[4 + 2 * number] = f"<< /Length {len(stream)} >>\nstream\n{stream}\nendstream"
    bodies[3 + 2 * count] = (
        f"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica /ToUnicode {4 + 2 * count} 0 R >>"
    )
    bodies[4 + 2 * count] = f"<< /Length {len(cmap)} >>\nstream\n{cmap}\nendstream"
    data = b"%PDF-1.4\n"
    offsets = []
    for number in sorted(bodies):
        offsets.append(len(data))
        data += f"{number} 0 obj\n{bodies[number]}\nendobj\n".encode("latin-1")
    table = "".join(f"{offset:010d} 00000 n \n" for offset in offsets)
    data += (
        f"xref\n0 {len(bodies) + 1}\n0000000000 65535 f \n{table}"
        f"trailer\n<< /Size {len(bodies) + 1} /Root 1 0 R >>\nstartxref\n{len(data)}\n%%EOF\n"
    ).encode("latin-1")
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(data)


def _lines(path: Path) -> list[str]:
    return [line.text(0) for sheet in Pdf(path).sheets() for line in sheet.lines()]


def test_reads_lines_of_all_pages_in_order(tmp_path: Path) -> None:
    first, second = _word(), _word()
    _pdf(tmp_path / "a.pdf", ("Генеральный полис № 1", first), (second, "General policy"))
    assert_that(
        _lines(tmp_path / "a.pdf"),
        contains_exactly("Генеральный полис № 1", first, second, "General policy"),
        "Pdf does not give the lines of every page in the order of the pages",
    )


def test_refuses_pdf_without_text_layer_with_the_name_of_the_file(tmp_path: Path) -> None:
    _pdf(tmp_path / "scan.pdf", ())
    assert_that(
        lambda: Pdf(tmp_path / "scan.pdf").sheets(),
        raises(UnreadableError, "scan.pdf: PDF без текстового слоя, документ не прочитан"),
        "Pdf does not refuse a scan without a text layer",
    )


def test_refuses_pdf_with_almost_no_text(tmp_path: Path) -> None:
    _pdf(tmp_path / "scan.pdf", ("12",))
    assert_that(
        lambda: Pdf(tmp_path / "scan.pdf").sheets(),
        raises(UnreadableError, "без текстового слоя"),
        "Pdf does not refuse a scan with a page number only",
    )


def test_source_reads_pdf_by_extension(tmp_path: Path) -> None:
    word = _word()
    _pdf(tmp_path / "a.pdf", (word, "Policy of cargo insurance"))
    assert_that(
        Source(tmp_path / "a.pdf").sheets()[0].lines()[0].text(0),
        equal_to(word),
        "Source does not read a pdf file by its extension",
    )


def test_source_refuses_broken_pdf_with_one_sentence(tmp_path: Path) -> None:
    (tmp_path / "a.pdf").write_bytes(b"not a pdf at all")
    assert_that(
        lambda: Source(tmp_path / "a.pdf").sheets(),
        raises(UnreadableError, "не удалось прочитать"),
        "Source does not refuse a broken pdf file with an understandable error",
    )
