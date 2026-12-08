from collections import defaultdict
from collections.abc import Mapping
from datetime import date
from typing import Final, Protocol, final

from app.domain.clause import Clause
from app.domain.errors import UnreadableError
from app.domain.field import Blank, Field
from app.itf.revisions import Asked, Checked, Cited, Findings, Stamp, Unread
from app.itf.sections import Sections
from app.llm.errors import TruncatedError
from app.llm.model import Model
from app.policy.package import Amendment, Package
from app.policy.schema.profile import Wording
from app.policy.wording import Editions


class Terms(Protocol):
    """Terms of a contract on one day, point by point of its general policy, with every
    amendment to all declarations that is in force on that day.

    A point is named as in the markup of the ITF template: a number of the policy, «Преамбула»
    or «Подписи сторон». The clause of a point holds the wording in force with its subpoints and
    refers to its sources, the standing wordings are the same revisions one by one in the order
    of subpoints, and the superseded ones are those that they replaced. A point that the policy
    does not have is absent and has no wordings; UnreadableError with the reason says that a
    person has to word the point.
    """

    def points(self) -> tuple[str, ...]: ...

    def clause(self, point: str) -> Clause: ...

    def standing(self, point: str) -> tuple[Wording, ...]: ...

    def superseded(self, point: str) -> tuple[Wording, ...]: ...

    def problems(self) -> tuple[str, ...]: ...


class Reading(Protocol):
    """Package of a policy read into the terms of the contract on one day."""

    def terms(self) -> Terms: ...


@final
class Moment:
    """Shipment that stands for a day of the contract itself: it starts on that day and belongs to
    no declaration, so that only amendments to every declaration govern it."""

    __slots__ = ("_day",)

    def __init__(self, day: date) -> None:
        self._day: Final = day

    def number(self) -> str:
        return ""

    def declaration(self) -> str:
        return ""

    def field(self, key: str) -> Field:
        return Blank(key)

    def start(self) -> date:
        return self._day


@final
class Stated:
    """Terms made of wordings that are already read, under the names of their points.

    The wording in force is chosen by the rule of the policy profile, D-33: on the day the later
    amendment and then the greater number wins, and a wording replaces its point with the points
    nested in it. A point with a doubt is not chosen at all.
    """

    __slots__ = ("_day", "_doubts", "_problems", "_wordings")

    def __init__(
        self,
        wordings: Mapping[str, tuple[Wording, ...]],
        doubts: Mapping[str, str],
        day: date,
        problems: tuple[str, ...],
    ) -> None:
        self._wordings: Final = wordings
        self._doubts: Final = doubts
        self._day: Final = day
        self._problems: Final = problems

    def points(self) -> tuple[str, ...]:
        return tuple(sorted(dict.fromkeys((*self._wordings, *self._doubts)), key=_place))

    def clause(self, point: str) -> Clause:
        return self._editions(point).clause(Moment(self._day))

    def standing(self, point: str) -> tuple[Wording, ...]:
        return self._editions(point).standing(Moment(self._day))

    def superseded(self, point: str) -> tuple[Wording, ...]:
        return self._editions(point).superseded(Moment(self._day))

    def problems(self) -> tuple[str, ...]:
        return self._problems

    def _editions(self, point: str) -> Editions:
        if point in self._doubts:
            raise UnreadableError(self._doubts[point])
        return Editions(point, self._wordings.get(point, ()))


@final
class Revising:
    """Reading of a package on a day: code splits the general policy into points, the model finds
    the changes of the amendments in force, one request per pack of amendments whose texts
    together fit the given number of characters, and code checks them against the text of each
    amendment, so the number of requests grows with the length of the amendments, not with their
    number. A pack whose answer is cut at the limit of tokens is asked again in two halves, down to
    single amendments.

    An amendment to named declarations and an amendment that takes effect after the day change
    no point: the model is not asked about them, and the problems name them. A file of
    amendments that could not be read leaves every point of the policy to a person, since
    nobody knows which points it changes. The number, entry
    into force and scope of an amendment come from the package, never from the model.
    """

    __slots__ = ("_day", "_model", "_package", "_size")

    def __init__(self, package: Package, model: Model, day: date, size: int) -> None:
        self._package: Final = package
        self._model: Final = model
        self._day: Final = day
        self._size: Final = size

    def terms(self) -> Terms:
        outline = Sections(self._package.policy()).survey()
        points = tuple(wording.point for _, wording in outline.wordings() if wording.point)
        active = tuple(
            amendment for amendment in self._package.amendments() if not self._idle(amendment)
        )
        revised = tuple(
            (amendment, self._revised(amendment, findings))
            for pack in self._packs(active)
            for amendment, findings in self._asked(pack, points)
        )
        wordings: defaultdict[str, tuple[Wording, ...]] = defaultdict(tuple)
        for point, wording in (
            *outline.wordings(),
            *(
                pair
                for amendment, findings in revised
                for pair in Stamp(amendment).wordings(findings.changes())
            ),
        ):
            wordings[point] += (wording,)
        found = (
            *outline.doubts(),
            *(doubt for _, findings in revised for doubt in findings.doubts()),
        )
        doubts = (
            *(
                (
                    name,
                    f"{lost.reference()}: файл из папки ДС не прочитан ({lost.reason()}), какие "
                    "пункты ГП он меняет, неизвестно, пункт читает специалист",
                )
                for lost in self._package.unread()
                for name in dict.fromkeys((*wordings, *(name for name, _ in found)))
            ),
            *found,
        )
        reasons: dict[str, str] = {}
        for point, reason in doubts:
            reasons.setdefault(point, reason)
        return Stated(
            wordings,
            reasons,
            self._day,
            tuple(
                dict.fromkeys(
                    (
                        *self._package.problems(),
                        *(idle for each in self._package.amendments() for idle in self._idle(each)),
                        *(problem for _, findings in revised for problem in findings.problems()),
                        *(reason for _, reason in doubts),
                    )
                )
            ),
        )

    def _packs(self, amendments: tuple[Amendment, ...]) -> tuple[tuple[Amendment, ...], ...]:
        packs: list[tuple[Amendment, ...]] = []
        for amendment in amendments:
            if packs and (
                sum(len(each.text()) for each in packs[-1]) + len(amendment.text()) <= self._size
            ):
                packs[-1] += (amendment,)
            else:
                packs.append((amendment,))
        return tuple(packs)

    def _asked(
        self, pack: tuple[Amendment, ...], points: tuple[str, ...]
    ) -> tuple[tuple[Amendment, Findings], ...]:
        try:
            return Asked(self._model, pack, points).findings()
        except TruncatedError:
            if len(pack) == 1:
                return (
                    (pack[0], Unread(pack[0], points, "ответ модели обрезан по пределу токенов")),
                )
            half = len(pack) // 2
            return (*self._asked(pack[:half], points), *self._asked(pack[half:], points))

    def _revised(self, amendment: Amendment, findings: Findings) -> Findings:
        text = amendment.text()
        label = f"ДС {amendment.number()} ({amendment.reference()})"
        return Checked(Cited(findings, text, label), text, label)

    def _idle(self, amendment: Amendment) -> tuple[str, ...]:
        label = f"{amendment.reference()}: ДС {amendment.number()}"
        if amendment.scope():
            return (
                f"{label} относится к декларациям {', '.join(amendment.scope())}, не применено",
            )
        if amendment.effective() > self._day:
            return (
                f"{label} вступает в силу {amendment.effective():%d.%m.%Y}, после даты "
                f"актуальности {self._day:%d.%m.%Y}, не применено",
            )
        return ()


def _place(point: str) -> tuple[int, int]:
    if point.isdigit():
        return (1, int(point))
    return (2, 0) if point == "Подписи сторон" else (0, 0)
