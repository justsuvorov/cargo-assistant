from datetime import date
from typing import Protocol


class Paper(Protocol):
    """Readable document of a policy package with a reference that an expert can look up."""

    def reference(self) -> str: ...

    def text(self) -> str: ...


class Amendment(Paper, Protocol):
    """Signed amendment whose number, entry into force and declarations are read by code.

    An empty scope means that the amendment concerns every declaration of the policy.
    """

    def number(self) -> int: ...

    def effective(self) -> date: ...

    def scope(self) -> tuple[str, ...]: ...


class Lost(Protocol):
    """File of a policy package that could not be read into text, with the reason."""

    def reference(self) -> str: ...

    def reason(self) -> str: ...


class Package(Protocol):
    """Documents of one policy told apart by their content, and what could not be settled.

    Each file that was left out and may matter, such as a draft amendment or a scan without
    text, is named in problems, so that the expert sees it before approving the profile. A file
    of the folder of amendments that could not be read is also given as unread, because nobody
    knows which points of the policy it changes.
    """

    def policy(self) -> Paper: ...

    def amendments(self) -> tuple[Amendment, ...]: ...

    def conditions(self) -> tuple[str, ...]: ...

    def carriers(self) -> tuple[str, ...]: ...

    def problems(self) -> tuple[str, ...]: ...

    def unread(self) -> tuple[Lost, ...]: ...
