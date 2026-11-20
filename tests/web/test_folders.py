import asyncio
import io
import random
import zipfile
from collections.abc import Awaitable
from contextlib import suppress
from pathlib import Path

from fastapi import HTTPException
from hamcrest import (
    assert_that,
    contains_exactly,
    equal_to,
    has_length,
    is_,
    less_than_or_equal_to,
)

from app.web.folders import CHUNK, TooLargeError, chosen, opened, received, scratch


class Fake:
    """Test double named fake: an upload that records the size of every read."""

    def __init__(self, name: str, data: bytes) -> None:
        self._name = name
        self._buffer = io.BytesIO(data)
        self.sizes: list[int] = []

    @property
    def filename(self) -> str | None:
        return self._name

    async def read(self, size: int = -1) -> bytes:
        self.sizes.append(size)
        return self._buffer.read(size)


def run[T](coroutine: Awaitable[T]) -> T:
    return asyncio.run(asyncio.wait_for(coroutine, timeout=10))


async def refusal(call: Awaitable[object]) -> bool:
    try:
        await call
    except HTTPException:
        return True
    return False


def zipped(entries: dict[str, bytes]) -> bytes:
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as archive:
        for name, data in entries.items():
            archive.writestr(name, data)
    return buffer.getvalue()


def test_reads_an_upload_only_in_pieces_of_a_fixed_size(tmp_path: Path) -> None:
    upload = Fake("a/b.bin", random.randbytes(CHUNK * 2 + 5))
    run(received([upload], CHUNK * 4, "Папка", tmp_path / "up"))
    assert_that(
        set(upload.sizes),
        equal_to({CHUNK}),
        "received does not read the upload in pieces of the fixed size",
    )


def test_stops_reading_as_soon_as_the_limit_is_passed(tmp_path: Path) -> None:
    upload = Fake("big.bin", random.randbytes(CHUNK * 10))
    with suppress(TooLargeError):
        run(received([upload], CHUNK + 1, "Папка", tmp_path / "up"))
    assert_that(
        len(upload.sizes),
        less_than_or_equal_to(2),
        "received does not stop reading once the limit is passed",
    )


def test_writes_the_bytes_of_an_upload_to_the_disk_unchanged(tmp_path: Path) -> None:
    data = random.randbytes(CHUNK + 7)
    found = run(received([Fake("x.bin", data)], CHUNK * 2, "Папка", tmp_path / "up"))
    assert_that(found[0].data(), equal_to(data), "received does not keep the bytes of the upload")


def test_removes_the_scratch_folder_after_an_error(tmp_path: Path) -> None:
    kept: list[Path] = []
    with suppress(TooLargeError), scratch(tmp_path / "in") as folder:
        kept.append(folder)
        run(received([Fake("big.bin", random.randbytes(CHUNK * 3))], CHUNK, "Папка", folder))
    assert_that(kept[0].exists(), is_(False), "scratch does not remove the folder after an error")


def test_removes_the_scratch_folder_after_success(tmp_path: Path) -> None:
    with scratch(tmp_path / "in") as folder:
        run(opened([Fake("p/a.docx", b"x")], CHUNK, folder))
    assert_that(
        list((tmp_path / "in").iterdir()),
        has_length(0),
        "scratch does not remove the folder after success",
    )


def test_refuses_a_zip_that_unpacks_larger_than_the_limit_and_leaves_nothing(
    tmp_path: Path,
) -> None:
    data = zipped({"p/a.bin": b"0" * 5000})
    with suppress(TooLargeError), scratch(tmp_path / "in") as folder:
        run(opened([Fake("p.zip", data)], 1000 + len(data), folder))
    assert_that(
        list((tmp_path / "in").iterdir()),
        has_length(0),
        "opened does not remove files after a refusal",
    )


def test_unpacks_a_zip_to_the_disk_and_cuts_the_wrapping_folder(tmp_path: Path) -> None:
    data = zipped({"Пакет/ГП.doc": b"1", "Пакет/ДС/ДС 1.doc": b"22"})
    with scratch(tmp_path / "in") as folder:
        name, files = run(opened([Fake("архив.zip", data)], 10000, folder))
        found = sorted((file.name(), file.data()) for file in files)
    assert_that(
        (name, found),
        equal_to(("Пакет", [("ГП.doc", b"1"), ("ДС/ДС 1.doc", b"22")])),
        "opened does not unpack a zip from the disk",
    )


def test_refuses_a_zip_entry_leading_out_of_the_folder(tmp_path: Path) -> None:
    with scratch(tmp_path / "in") as folder:
        refused = run(
            refusal(opened([Fake("p.zip", zipped({"../evil.doc": b"x"}))], 10000, folder))
        )
    assert_that(refused, is_(True), "opened does not refuse an entry leading out of the folder")


def test_drops_an_empty_conditions_field_and_cuts_the_path(tmp_path: Path) -> None:
    with scratch(tmp_path / "in") as folder:
        found = run(chosen([Fake("", b""), Fake("C:\a\\условия.txt", b"data")], 100, folder))
        names = [file.name() for file in found]
    assert_that(names, contains_exactly("условия.txt"), "chosen does not cut the path")
