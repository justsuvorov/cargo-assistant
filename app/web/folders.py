import shutil
import tempfile
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path, PurePosixPath
from typing import Protocol

from fastapi import HTTPException, UploadFile

from app.storage.archive import Disked, Extracted, Spooled, Stored
from app.storage.errors import BrokenError, EscapeError, LimitError
from app.storage.tree import Tree


class TooLargeError(Exception):
    """Upload that is larger than the limit of the settings."""


_MEGABYTE = 1048576
CHUNK = 1024 * 1024


def megabytes(limit: int) -> str:
    """Limit in bytes as the text a user reads: whole megabytes, or kilobytes when smaller."""
    return f"{limit // _MEGABYTE} МБ" if limit >= _MEGABYTE else f"{max(limit // 1024, 1)} КБ"


@contextmanager
def scratch(root: Path) -> Iterator[Path]:
    """Folder inside the working folder of the service for the files of one request; it is
    removed with everything in it when the request ends, whatever the way it ends."""
    root.mkdir(parents=True, exist_ok=True)
    folder = Path(tempfile.mkdtemp(dir=root))
    try:
        yield folder
    finally:
        shutil.rmtree(folder, ignore_errors=True)


class Upload(Protocol):
    """File of a form that is read piece by piece."""

    @property
    def filename(self) -> str | None: ...

    async def read(self, size: int = -1) -> bytes: ...


async def received(
    files: list[UploadFile] | list[Upload], limit: int, what: str, folder: Path
) -> list[Spooled]:
    """Files of a form written to the folder piece by piece; writing stops as soon as their
    total passes the limit, and nothing is read whole into memory."""
    folder.mkdir(parents=True, exist_ok=True)
    found: list[Spooled] = []
    total = 0
    for number, file in enumerate(files):
        target = folder / str(number)
        with target.open("wb") as writing:
            while piece := await file.read(CHUNK):
                total += len(piece)
                if total > limit:
                    raise TooLargeError(
                        f"{what} больше допустимых {megabytes(limit)}, загрузка отменена"
                    )
                writing.write(piece)
        found.append(Disked(file.filename or "", target))
    return found


async def opened(
    files: list[UploadFile] | list[Upload], limit: int, folder: Path
) -> tuple[str, tuple[Stored, ...]]:
    """Name and files of the folder that a user chose in the browser or packed into one zip;
    the folder, also unpacked from a zip, may not be larger than the limit in bytes. The files
    lie in the given folder of the request."""
    if not files:
        raise HTTPException(status_code=400, detail="Файлы папки не выбраны")
    uploaded: tuple[Stored, ...] = tuple(await received(files, limit, "Папка", folder / "upload"))
    zipped = len(uploaded) == 1 and uploaded[0].name().lower().endswith(".zip")
    try:
        tree = Tree(
            Extracted(folder / "upload" / "0", folder / "unpacked", limit).files()
            if zipped
            else uploaded
        )
        found = tree.files()
        name = tree.name() or (PurePosixPath(uploaded[0].name()).stem if zipped else "")
    except LimitError as error:
        raise TooLargeError(
            f"Папка больше допустимых {megabytes(limit)}, загрузка отменена"
        ) from error
    except (EscapeError, BrokenError) as error:
        raise HTTPException(status_code=400, detail=str(error)) from error
    return name or "Папка без названия", found


async def chosen(
    files: list[UploadFile] | list[Upload] | None, limit: int, folder: Path
) -> tuple[Stored, ...]:
    """Special conditions file of the client that a user chose apart from the folder, if any:
    a field left empty by the browser gives nothing, a path is cut to the name of the file;
    the file may not be larger than the limit in bytes."""
    found: list[Stored] = []
    for file in await received(files or [], limit, "Файл особых условий", folder / "conditions"):
        if file.name() and file.size():
            found.append(file.named(PurePosixPath(file.name().replace("\\", "/")).name))
    return tuple(found)
