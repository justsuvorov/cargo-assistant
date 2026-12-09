from typing import Final, Protocol, final

from app.policy.package import Amendment, Lost, Paper


class Extras(Protocol):
    """Special conditions and carriers of a policy, one entry per line of their files."""

    def conditions(self) -> tuple[str, ...]: ...

    def carriers(self) -> tuple[str, ...]: ...


@final
class Listed:
    """Special conditions and carriers that are already read."""

    __slots__ = ("_carriers", "_conditions")

    def __init__(self, conditions: tuple[str, ...], carriers: tuple[str, ...]) -> None:
        self._conditions: Final = conditions
        self._carriers: Final = carriers

    def conditions(self) -> tuple[str, ...]:
        return self._conditions

    def carriers(self) -> tuple[str, ...]:
        return self._carriers


class Gaps(Protocol):
    """What could not be settled in a package: problems for the expert and the unread files."""

    def problems(self) -> tuple[str, ...]: ...

    def unread(self) -> tuple[Lost, ...]: ...


@final
class Noted:
    """Gaps of a package that are already known."""

    __slots__ = ("_problems", "_unread")

    def __init__(self, problems: tuple[str, ...], unread: tuple[Lost, ...]) -> None:
        self._problems: Final = problems
        self._unread: Final = unread

    def problems(self) -> tuple[str, ...]:
        return self._problems

    def unread(self) -> tuple[Lost, ...]:
        return self._unread


@final
class Assembled:
    """Package of a policy whose parts are already read, with the gaps found on the way."""

    __slots__ = ("_amendments", "_extras", "_gaps", "_policy")

    def __init__(
        self,
        policy: Paper,
        amendments: tuple[Amendment, ...],
        extras: Extras,
        gaps: Gaps,
    ) -> None:
        self._policy: Final = policy
        self._amendments: Final = amendments
        self._extras: Final = extras
        self._gaps: Final = gaps

    def policy(self) -> Paper:
        return self._policy

    def amendments(self) -> tuple[Amendment, ...]:
        return self._amendments

    def conditions(self) -> tuple[str, ...]:
        return self._extras.conditions()

    def carriers(self) -> tuple[str, ...]:
        return self._extras.carriers()

    def problems(self) -> tuple[str, ...]:
        return self._gaps.problems()

    def unread(self) -> tuple[Lost, ...]:
        return self._gaps.unread()
