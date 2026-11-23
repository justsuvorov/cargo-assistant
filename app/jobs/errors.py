from typing import final


@final
class WaitingError(Exception):
    """Job that cannot go on until something happens outside it, such as a built profile."""

    __slots__ = ()


@final
class MissingProfileError(Exception):
    """Policy that has no profile yet or does not exist."""

    __slots__ = ()


@final
class NotReadyError(Exception):
    """Profile version that could not be saved because another version took its number."""

    __slots__ = ()


@final
class LostError(Exception):
    """Attempt of a job that was stopped or taken away and so must write nothing."""

    __slots__ = ()


@final
class MissingWorkspaceError(Exception):
    """Session that does not exist or belongs to another user."""

    __slots__ = ()


@final
class ChoiceError(Exception):
    """Choice of declarations that cannot be started: it is empty, names a file that is not in
    the folder, or the session was started before."""

    __slots__ = ()


@final
class SchemaVersionError(Exception):
    """Saved profile whose schema version is unknown to this build, newer or broken."""

    __slots__ = ()
