import asyncio
import os
import random
import string
import uuid
from pathlib import Path

import pytest
from hamcrest import assert_that, equal_to, raises
from sqlalchemy import make_url, select
from sqlalchemy.ext.asyncio import create_async_engine

from app.core.clock import Utc
from app.jobs.building import Workbench
from app.jobs.database import Database
from app.jobs.errors import ChoiceError, MissingWorkspaceError
from app.jobs.models import Base, Declaration, Job, Policy, PolicyProfile, Workspace
from app.jobs.queue import Queue
from app.jobs.workspaces import Filing
from app.storage.archive import Blob
from app.storage.disk import DiskStorage
from app.storage.layout import Keys

_FIRST = "Декларации/Июнь/508.xls"
_SECOND = "Декларации/Июнь/511.xlsx"


class Recording:
    """Test double named recording."""

    def __init__(self) -> None:
        self.lines: list[str] = []

    def info(self, message: str, job_id: int, declaration_id: int) -> None:
        self.lines.append(f"{message}, job_id={job_id}, declaration_id={declaration_id}")

    def warning(self, message: str, job_id: int, declaration_id: int) -> None:
        self.lines.append(f"{message}, job_id={job_id}, declaration_id={declaration_id}")

    def error(self, message: str, job_id: int, declaration_id: int) -> None:
        self.lines.append(f"{message}, job_id={job_id}, declaration_id={declaration_id}")


def word() -> str:
    return "".join(random.choices(string.ascii_lowercase, k=8))


def folder(policy: bytes = b"policy") -> tuple[Blob, ...]:
    return (
        Blob("ГП.docx", policy),
        Blob("ДС/ДС 1.docx", b"addendum"),
        Blob(_FIRST, b"first"),
        Blob(_SECOND, b"second"),
    )


async def prepare(path: Path) -> tuple[Database, Filing]:
    database = Database(f"sqlite+aiosqlite:///{path / 'w.db'}")
    async with database.session() as session:
        connection = await session.connection()
        await connection.run_sync(Base.metadata.create_all)
        await session.commit()
    storage = DiskStorage(path / "files")
    filing = Filing(
        database,
        Queue(database, Utc()),
        (storage, Keys(), Workbench(storage, path / "home")),
        (Utc(), Recording()),
    )
    return database, filing


async def opens_folder(tmp_path: Path) -> tuple[list[str], str, bool, bool]:
    database, filing = await prepare(tmp_path)
    owner = word()
    number = await filing.open(owner, "Иванов", "Пример", folder())
    async with database.session() as session:
        row = await session.get(Workspace, number)
    stored = DiskStorage(tmp_path / "files").exists(f"{owner}/{number}/folder/{_FIRST}")
    await database.close()
    assert row is not None
    return list(row.found), row.owner_name, stored, row.owner == owner and bool(row.package_sha)


def test_opens_the_folder_and_lists_its_declarations_under_the_owner(tmp_path: Path) -> None:
    assert_that(
        asyncio.run(asyncio.wait_for(opens_folder(tmp_path), 60)),
        equal_to(([_FIRST, _SECOND], "Иванов", True, True)),
        "Opened folder is not stored under the owner with its declarations listed",
    )


async def starts_chosen_declarations(
    tmp_path: Path,
) -> tuple[list[tuple[str, str, str]], list[str]]:
    database, filing = await prepare(tmp_path)
    owner = word()
    number = await filing.open(owner, "Иванов", "Пример", folder())
    await filing.start(owner, number, (_SECOND,))
    async with database.session() as session:
        declarations = (await session.scalars(select(Declaration))).all()
        jobs = (await session.scalars(select(Job).order_by(Job.id))).all()
        found = [(each.owner, each.file_name, each.file_key) for each in declarations]
        kinds = [f"{each.kind}:{each.uploaded_by}" for each in jobs]
    await database.close()
    return found, kinds


def test_starts_a_job_for_each_chosen_declaration_and_one_for_the_profile(tmp_path: Path) -> None:
    found, kinds = asyncio.run(asyncio.wait_for(starts_chosen_declarations(tmp_path), 60))
    assert_that(
        (len(found), found[0][1], found[0][2].endswith(f"/folder/{_SECOND}"), kinds),
        equal_to((1, "511.xlsx", True, ["profile_build:Иванов", "reconcile:Иванов"])),
        "Start does not queue the build of the profile and one job per chosen declaration",
    )


async def starts_twice(tmp_path: Path, *, built: str) -> tuple[int, int]:
    database, filing = await prepare(tmp_path)
    owner = word()
    first = await filing.open(owner, "A", "Пример", folder())
    await filing.start(owner, first, (_FIRST,))
    async with database.session() as session:
        policy = (await session.scalars(select(Policy))).one()
        if built == "profile":
            session.add(
                PolicyProfile(
                    policy_id=policy.id, version=1, body={}, status="approved", approved_by="x"
                )
            )
        if built == "failed":
            job = await session.get(Job, policy.job_id)
            assert job is not None
            job.status = "failed"
        await session.commit()
    second = await filing.open(owner, "A", "Пример", folder())
    await filing.start(owner, second, (_FIRST,))
    async with database.session() as session:
        policies = len((await session.scalars(select(Policy))).all())
        builds = len((await session.scalars(select(Job).where(Job.kind == "profile_build"))).all())
    await database.close()
    return policies, builds


def test_builds_the_profile_of_the_same_files_again_in_the_next_session(tmp_path: Path) -> None:
    assert_that(
        asyncio.run(asyncio.wait_for(starts_twice(tmp_path, built="profile"), 60)),
        equal_to((2, 2)),
        "Next session does not build its own profile for the same files",
    )


def test_builds_a_new_profile_while_the_build_of_an_earlier_session_goes(tmp_path: Path) -> None:
    assert_that(
        asyncio.run(asyncio.wait_for(starts_twice(tmp_path, built="none"), 60)),
        equal_to((2, 2)),
        "Next session does not build its own profile while an earlier build goes",
    )


def test_builds_the_profile_again_after_a_failed_build(tmp_path: Path) -> None:
    assert_that(
        asyncio.run(asyncio.wait_for(starts_twice(tmp_path, built="failed"), 60)),
        equal_to((2, 2)),
        "A failed build of the profile is not repeated by the next session",
    )


async def starts_two_declarations(tmp_path: Path) -> tuple[int, int, set[int | None]]:
    database, filing = await prepare(tmp_path)
    owner = word()
    number = await filing.open(owner, "A", "Пример", folder())
    await filing.start(owner, number, (_FIRST, _SECOND))
    async with database.session() as session:
        policies = len((await session.scalars(select(Policy))).all())
        builds = len((await session.scalars(select(Job).where(Job.kind == "profile_build"))).all())
        workspace = await session.get(Workspace, number)
    await database.close()
    assert workspace is not None
    return policies, builds, {workspace.policy_id}


def test_gives_all_declarations_of_a_session_one_policy_and_one_build(tmp_path: Path) -> None:
    policies, builds, _ = asyncio.run(asyncio.wait_for(starts_two_declarations(tmp_path), 60))
    assert_that(
        (policies, builds),
        equal_to((1, 1)),
        "Declarations of one session do not share one policy and one build of its profile",
    )


async def keeps_policies_of_two_owners_apart(tmp_path: Path) -> int:
    database, filing = await prepare(tmp_path)
    for owner in (word(), word()):
        number = await filing.open(owner, "A", "Пример", folder())
        await filing.start(owner, number, (_FIRST,))
    async with database.session() as session:
        found = len((await session.scalars(select(Policy))).all())
    await database.close()
    return found


def test_gives_each_owner_a_policy_for_the_same_files(tmp_path: Path) -> None:
    assert_that(
        asyncio.run(asyncio.wait_for(keeps_policies_of_two_owners_apart(tmp_path), 60)),
        equal_to(2),
        "Two owners do not get a policy each for the same files",
    )


async def starts_as(tmp_path: Path, who: str, chosen: tuple[str, ...], times: int) -> None:
    database, filing = await prepare(tmp_path)
    number = await filing.open("owner", "A", "Пример", folder())
    try:
        for _ in range(times):
            await filing.start(who, number, chosen)
    finally:
        await database.close()


def test_refuses_to_start_the_session_of_another_owner(tmp_path: Path) -> None:
    assert_that(
        lambda: asyncio.run(asyncio.wait_for(starts_as(tmp_path, "intruder", (_FIRST,), 1), 60)),
        raises(MissingWorkspaceError),
        "Session of another owner is not refused when it is started",
    )


def test_refuses_an_empty_choice(tmp_path: Path) -> None:
    assert_that(
        lambda: asyncio.run(asyncio.wait_for(starts_as(tmp_path, "owner", (), 1), 60)),
        raises(ChoiceError),
        "Empty choice of declarations is not refused",
    )


def test_refuses_a_file_that_is_not_among_found_declarations(tmp_path: Path) -> None:
    assert_that(
        lambda: asyncio.run(asyncio.wait_for(starts_as(tmp_path, "owner", ("ГП.docx",), 1), 60)),
        raises(ChoiceError),
        "A file that is not a declaration of the folder is started",
    )


def test_refuses_to_start_a_session_twice(tmp_path: Path) -> None:
    assert_that(
        lambda: asyncio.run(asyncio.wait_for(starts_as(tmp_path, "owner", (_FIRST,), 2), 60)),
        raises(ChoiceError),
        "Second start of a session is not refused",
    )


async def administer(url: str, statement: str) -> None:
    engine = create_async_engine(url, isolation_level="AUTOCOMMIT")
    async with engine.connect() as connection:
        await connection.exec_driver_sql(statement)
    await engine.dispose()


async def starts_at_once_on_postgres(tmp_path: Path) -> tuple[int, int, int]:
    base = os.environ["TEST_DATABASE_URL"]
    name = f"t36_{uuid.uuid4().hex}"
    await administer(base, f"CREATE DATABASE {name}")
    try:
        database = Database(make_url(base).set(database=name).render_as_string(False))
        async with database.session() as session:
            connection = await session.connection()
            await connection.run_sync(Base.metadata.create_all)
            await session.commit()
        storage = DiskStorage(tmp_path / "files")
        filing = Filing(
            database,
            Queue(database, Utc()),
            (storage, Keys(), Workbench(storage, tmp_path / "home")),
            (Utc(), Recording()),
        )
        owner = word()
        first = await filing.open(owner, "A", "Пример", folder())
        second = await filing.open(owner, "A", "Пример", folder())
        await asyncio.gather(
            filing.start(owner, first, (_FIRST,)), filing.start(owner, second, (_SECOND,))
        )
        async with database.session() as session:
            policies = len((await session.scalars(select(Policy))).all())
            builds = len(
                (await session.scalars(select(Job).where(Job.kind == "profile_build"))).all()
            )
            declarations = len((await session.scalars(select(Declaration))).all())
        await database.close()
        return policies, builds, declarations
    finally:
        await administer(base, f"DROP DATABASE IF EXISTS {name} WITH (FORCE)")


@pytest.mark.postgres
@pytest.mark.skipif(not os.environ.get("TEST_DATABASE_URL"), reason="TEST_DATABASE_URL is unset")
def test_gives_two_sessions_started_at_once_a_policy_and_a_build_each_on_postgres(
    tmp_path: Path,
) -> None:
    assert_that(
        asyncio.run(asyncio.wait_for(starts_at_once_on_postgres(tmp_path), 120)),
        equal_to((2, 2, 2)),
        "Two sessions started at once do not each get a policy and a build of their own",
    )


async def journals_start(tmp_path: Path) -> tuple[list[str], int]:
    database = Database(f"sqlite+aiosqlite:///{tmp_path / 'j.db'}")
    async with database.session() as session:
        connection = await session.connection()
        await connection.run_sync(Base.metadata.create_all)
        await session.commit()
    storage = DiskStorage(tmp_path / "files")
    journal = Recording()
    filing = Filing(
        database,
        Queue(database, Utc()),
        (storage, Keys(), Workbench(storage, tmp_path / "home")),
        (Utc(), journal),
    )
    owner = word()
    number = await filing.open(owner, "Иванов", "Пример", folder())
    await filing.start(owner, number, (_FIRST, _SECOND))
    await database.close()
    return journal.lines, number


def test_journals_the_start_of_the_session_with_its_number_and_count(tmp_path: Path) -> None:
    lines, number = asyncio.run(asyncio.wait_for(journals_start(tmp_path), 60))
    assert_that(
        f"Сессия {number}: запущено деклараций — 2, job_id=0, declaration_id=0" in lines,
        equal_to(True),
        "Start does not write the number of the session and the count of declarations",
    )


async def opens_with_chosen_conditions(tmp_path: Path) -> tuple[str, bool, list[str], bool]:
    database, filing = await prepare(tmp_path)
    owner = word()
    number = await filing.open(
        owner,
        "A",
        "Пример",
        (*folder(), Blob("Особые условия/старое.txt", "Старое".encode())),
        (Blob("новое.txt", "Новое".encode()),),
    )
    async with database.session() as session:
        row = await session.get(Workspace, number)
    await database.close()
    assert row is not None
    stored = DiskStorage(tmp_path / "files").exists(f"{owner}/{number}/conditions/новое.txt")
    return row.client_file, row.client_chosen, row.client_lines, stored


def test_chosen_conditions_file_replaces_the_one_of_the_folder_and_lies_under_the_session(
    tmp_path: Path,
) -> None:
    assert_that(
        asyncio.run(asyncio.wait_for(opens_with_chosen_conditions(tmp_path), 60)),
        equal_to(("новое.txt", True, ["Новое"], True)),
        "Chosen conditions file does not replace the folder one or does not lie under the session",
    )


async def opens_with_folder_conditions(tmp_path: Path) -> tuple[str, bool, list[str]]:
    database, filing = await prepare(tmp_path)
    number = await filing.open(
        word(), "A", "Пример", (*folder(), Blob("Особые условия/старое.txt", "Старое".encode()))
    )
    async with database.session() as session:
        row = await session.get(Workspace, number)
    await database.close()
    assert row is not None
    return row.client_file, row.client_chosen, row.client_lines


def test_takes_the_conditions_file_of_the_folder_when_none_is_chosen(tmp_path: Path) -> None:
    assert_that(
        asyncio.run(asyncio.wait_for(opens_with_folder_conditions(tmp_path), 60)),
        equal_to(("Особые условия/старое.txt", False, ["Старое"])),
        "Conditions file of the folder is not taken when none is chosen",
    )
