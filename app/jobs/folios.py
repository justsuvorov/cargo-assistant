from dataclasses import dataclass
from typing import Final, Protocol, final

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError

from app.domain.policy import Policy as Reference
from app.jobs.database import Sessions
from app.jobs.errors import MissingProfileError, NotReadyError
from app.jobs.models import Policy, PolicyProfile
from app.jobs.schemas import Upgraded
from app.policy.approved import Approved
from app.policy.schema.profile import Profile

_ATTEMPTS = 5


@final
@dataclass(frozen=True)
class Version:
    """One saved version of a profile with the version of the prompt it was extracted by."""

    number: int
    profile: Profile
    prompt: str = ""


@final
@dataclass(frozen=True)
class Taken:
    """Profile that a declaration is checked by: the policy that answers from it, the version,
    its status (built, or missing when there is none) and the problems of the package."""

    policy: Reference
    version: int
    status: str
    problems: tuple[str, ...]
    insurer: str = ""
    prompt: str = ""


class Folio(Protocol):
    """Versions of the profile of every policy; the latest one is in force."""

    async def save(self, policy_id: int, profile: Profile, prompt: str = "") -> int: ...

    async def latest(self, policy_id: int) -> Version: ...

    async def taken(self, policy_id: int) -> Taken: ...


@final
class Folios:
    """Folio in the database. A build is always a new version, and the latest one is in force
    for reconciliation."""

    __slots__ = ("_sessions",)

    def __init__(self, sessions: Sessions) -> None:
        self._sessions: Final = sessions

    async def save(self, policy_id: int, profile: Profile, prompt: str = "") -> int:
        for _ in range(_ATTEMPTS):
            try:
                return await self._saved(policy_id, profile, prompt)
            except IntegrityError:
                continue
        raise NotReadyError(f"Не удалось сохранить версию профиля полиса {policy_id}, повторите")

    async def _saved(self, policy_id: int, profile: Profile, prompt: str) -> int:
        async with self._sessions.session() as session:
            policy = await session.get(Policy, policy_id)
            if policy is None:
                raise MissingProfileError(f"Полис {policy_id} не найден")
            last = await session.scalar(
                select(PolicyProfile.version)
                .where(PolicyProfile.policy_id == policy_id)
                .order_by(PolicyProfile.version.desc())
                .limit(1)
            )
            number = (last or 0) + 1
            session.add(
                PolicyProfile(
                    policy_id=policy_id,
                    version=number,
                    body=profile.model_dump(mode="json"),
                    prompt_version=prompt[:64],
                )
            )
            policy.number = profile.number[:64] or policy.number
            policy.insured = profile.insurer[:255] or policy.insured
            await session.commit()
            return number

    async def latest(self, policy_id: int) -> Version:
        async with self._sessions.session() as session:
            row = await session.scalar(
                select(PolicyProfile)
                .where(PolicyProfile.policy_id == policy_id)
                .order_by(PolicyProfile.version.desc())
                .limit(1)
            )
        if row is None:
            raise MissingProfileError(f"У полиса {policy_id} ещё нет профиля")
        return self._version(row)

    async def taken(self, policy_id: int) -> Taken:
        async with self._sessions.session() as session:
            rows = (
                await session.scalars(
                    select(PolicyProfile)
                    .where(PolicyProfile.policy_id == policy_id)
                    .order_by(PolicyProfile.version.desc())
                )
            ).all()
        if not rows:
            raise MissingProfileError(f"У полиса {policy_id} ещё нет профиля")
        row = rows[0]
        profile = self._version(row).profile
        return Taken(
            Approved(profile),
            row.version,
            "built",
            profile.problems,
            profile.insurer,
            row.prompt_version,
        )

    def _version(self, row: PolicyProfile) -> Version:
        return Version(
            row.version,
            Upgraded(row.body).profile(),
            row.prompt_version,
        )
