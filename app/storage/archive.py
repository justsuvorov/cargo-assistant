import io
import shutil
from pathlib import Path
from typing import Final, Protocol, final
from zipfile import ZIP_DEFLATED, BadZipFile, ZipFile, ZipInfo

from app.storage.disk import Storage
from app.storage.errors import BrokenError, LimitError
from app.storage.relative import Relative

_ENTRIES = 2000
_BYTES = 512 * 1024 * 1024
_UTF8_FLAG = 0x800
_CHUNK = 1024 * 1024


class Stored(Protocol):
    """File of an uploaded package with its path inside the package."""

    def name(self) -> str: ...

    def data(self) -> bytes: ...

    def size(self) -> int: ...

    def named(self, name: str) -> "Stored": ...

    def store(self, storage: Storage, key: str) -> None: ...


class Spooled(Stored, Protocol):
    """File of an upload that lies on the disk of the service."""

    def path(self) -> Path: ...


@final
class Blob:
    """File that is already in memory."""

    __slots__ = ("_data", "_name")

    def __init__(self, name: str, data: bytes) -> None:
        self._name: Final = name
        self._data: Final = data

    def name(self) -> str:
        return self._name

    def data(self) -> bytes:
        return self._data

    def size(self) -> int:
        return len(self._data)

    def named(self, name: str) -> Stored:
        return Blob(name, self._data)

    def store(self, storage: Storage, key: str) -> None:
        storage.save(key, self._data)


@final
class Disked:
    """File that lies on the disk and is read only when asked for; the storage takes it over
    by moving, so the bytes are never held whole in memory."""

    __slots__ = ("_name", "_path")

    def __init__(self, name: str, path: Path) -> None:
        self._name: Final = name
        self._path: Final = path

    def name(self) -> str:
        return self._name

    def data(self) -> bytes:
        return self._path.read_bytes()

    def size(self) -> int:
        return self._path.stat().st_size

    def path(self) -> Path:
        return self._path

    def named(self, name: str) -> Stored:
        return Disked(name, self._path)

    def store(self, storage: Storage, key: str) -> None:
        storage.adopt(key, self._path)


class Unpacked(Protocol):
    """Files that an archive holds."""

    def files(self) -> tuple[Stored, ...]: ...


class Listing(Protocol):
    """Files of an archive that are safe to unpack, with the names they have in the package."""

    def listed(self) -> tuple[tuple[str, ZipInfo], ...]: ...


@final
class Entries:
    """Files of an opened zip archive with names restored and every path checked against
    leaving the folder.

    A name without the UTF-8 flag is read from UTF-8 when the bytes are valid UTF-8 and from
    cp866 otherwise. A name that is already Unicode, as the zipfile module makes it from the
    Unicode path field of an entry, cannot be encoded back to cp437 and is never recoded.
    Service files and folders are left out; the size is bounded.
    """

    __slots__ = ("_archive",)

    def __init__(self, archive: ZipFile) -> None:
        self._archive: Final = archive

    def listed(self) -> tuple[tuple[str, ZipInfo], ...]:
        infos = [item for item in self._archive.infolist() if not item.is_dir()]
        if len(infos) > _ENTRIES or sum(item.file_size for item in infos) > _BYTES:
            raise BrokenError("Архив слишком велик для распаковки")
        named = [(Relative(self._name(item)), item) for item in infos]
        return tuple((path.path(), item) for path, item in named if not path.service())

    def _name(self, item: ZipInfo) -> str:
        if item.flag_bits & _UTF8_FLAG:
            return item.filename
        try:
            raw = item.filename.encode("cp437")
        except UnicodeEncodeError:
            return item.filename
        try:
            return raw.decode("utf-8")
        except UnicodeDecodeError:
            return raw.decode("cp866", errors="replace")


@final
class Unzipped:
    """Files of a zip archive held in memory, unpacked into memory."""

    __slots__ = ("_data",)

    def __init__(self, data: bytes) -> None:
        self._data: Final = data

    def files(self) -> tuple[Stored, ...]:
        try:
            with ZipFile(io.BytesIO(self._data)) as archive:
                return tuple(
                    Blob(name, archive.read(item)) for name, item in Entries(archive).listed()
                )
        except BadZipFile as error:
            raise BrokenError("Архив повреждён или не является zip") from error


@final
class Extracted:
    """Files of a zip archive that lies on the disk, unpacked file by file into a folder on the
    disk; no file is held whole in memory.

    The bytes of all files are counted from the headers before anything is written, and an
    archive that holds more than the limit is refused.
    """

    __slots__ = ("_folder", "_limit", "_source")

    def __init__(self, source: Path, folder: Path, limit: int) -> None:
        self._source: Final = source
        self._folder: Final = folder
        self._limit: Final = limit

    def files(self) -> tuple[Stored, ...]:
        try:
            with ZipFile(self._source) as archive:
                listed = Entries(archive).listed()
                if sum(item.file_size for _, item in listed) > self._limit:
                    raise LimitError("Архив после распаковки больше допустимого размера")
                self._folder.mkdir(parents=True, exist_ok=True)
                found: list[Stored] = []
                for number, (name, item) in enumerate(listed):
                    target = self._folder / str(number)
                    with archive.open(item) as reading, target.open("wb") as writing:
                        shutil.copyfileobj(reading, writing, _CHUNK)
                    found.append(Disked(name, target))
                return tuple(found)
        except BadZipFile as error:
            raise BrokenError("Архив повреждён или не является zip") from error


@final
class Zipped:
    """Zip archive made of files that are already in memory, under the names they have."""

    __slots__ = ("_files",)

    def __init__(self, files: tuple[Stored, ...]) -> None:
        self._files: Final = files

    def data(self) -> bytes:
        buffer = io.BytesIO()
        with ZipFile(buffer, "w", ZIP_DEFLATED) as archive:
            for file in self._files:
                archive.writestr(file.name(), file.data())
        return buffer.getvalue()
