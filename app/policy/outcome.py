from typing import Final, Protocol, final

from app.policy.package import Lost


class Outcome[T](Protocol):
    """What a step of reading a policy folder found, and what it could not settle."""

    def items(self) -> tuple[T, ...]: ...

    def problems(self) -> tuple[str, ...]: ...


class Surveyed[T](Protocol):
    """Step of reading a policy folder whose result is an outcome."""

    def survey(self) -> Outcome[T]: ...


@final
class Result[T]:
    """Outcome that is already known: found items and problems for the expert."""

    __slots__ = ("_items", "_problems")

    def __init__(self, items: tuple[T, ...], problems: tuple[str, ...]) -> None:
        self._items: Final = items
        self._problems: Final = problems

    def items(self) -> tuple[T, ...]:
        return self._items

    def problems(self) -> tuple[str, ...]:
        return self._problems


class Partial[T](Outcome[T], Protocol):
    """Outcome of a step that also names the files it could not read at all."""

    def unread(self) -> tuple[Lost, ...]: ...


@final
class Gapped[T]:
    """Partial outcome that is already known: found items, problems and unread files."""

    __slots__ = ("_items", "_problems", "_unread")

    def __init__(
        self, items: tuple[T, ...], problems: tuple[str, ...], unread: tuple[Lost, ...]
    ) -> None:
        self._items: Final = items
        self._problems: Final = problems
        self._unread: Final = unread

    def items(self) -> tuple[T, ...]:
        return self._items

    def problems(self) -> tuple[str, ...]:
        return self._problems

    def unread(self) -> tuple[Lost, ...]:
        return self._unread
