import asyncio
import random
import sqlite3
from pathlib import Path

from hamcrest import assert_that, equal_to
from sqlalchemy import select

from app.jobs.database import Database
from app.jobs.ledger import Booked
from app.jobs.models import Base, LLMCall
from app.llm.ledger import Logged, Measured, Route


async def booked_rows(path: Path, jobs: tuple[int, int]) -> list[tuple[int, str, str, str, int]]:
    database = Database(f"sqlite+aiosqlite:///{path / 'l.db'}")
    async with database.session() as session:
        connection = await session.connection()
        await connection.run_sync(Base.metadata.create_all)
        await session.commit()
    loop = asyncio.get_running_loop()
    for job in jobs:
        ledger = Booked(database, loop, job, 10.0)
        call = Logged(
            "semantic",
            Route("vsk", "model-" + str(job)),
            "h" * 64,
            Measured((random.randint(1, 9), 2), 0.5, valid=True),
        )
        await asyncio.to_thread(ledger.record, call)
    async with database.session() as session:
        rows = (await session.execute(select(LLMCall).order_by(LLMCall.id))).scalars().all()
        found = [
            (r.job_id or 0, r.provider, r.model, r.prompt_hash[:1], r.tokens_out) for r in rows
        ]
    await database.close()
    return found


def test_writes_one_row_per_call_with_job_id(tmp_path: Path) -> None:
    first, second = random.randint(1, 50), random.randint(51, 99)
    rows = asyncio.run(asyncio.wait_for(booked_rows(tmp_path, (first, second)), 30))
    assert_that(
        rows,
        equal_to(
            [
                (first, "vsk", f"model-{first}", "h", 2),
                (second, "vsk", f"model-{second}", "h", 2),
            ]
        ),
        "Ledger does not write two rows with their job ids",
    )


async def failing(path: Path) -> str:
    database = Database(f"sqlite+aiosqlite:///{path / 'f.db'}")
    ledger = Booked(database, asyncio.get_running_loop(), 1, 10.0)
    call = Logged("semantic", Route("vsk", "m"), "h", Measured((1, 1), 0.1, valid=True))
    try:
        await asyncio.to_thread(ledger.record, call)
    except Exception as error:
        return type(error).__name__
    finally:
        await database.close()
    return ""


def test_raises_when_table_is_missing(tmp_path: Path) -> None:
    sqlite3.connect(tmp_path / "f.db").close()
    assert_that(
        asyncio.run(asyncio.wait_for(failing(tmp_path), 30)),
        equal_to("OperationalError"),
        "Ledger does not raise when the write fails",
    )


async def outcome_of_invalid_call(path: Path) -> tuple[str, bool]:
    database = Database(f"sqlite+aiosqlite:///{path / 'o.db'}")
    async with database.session() as session:
        connection = await session.connection()
        await connection.run_sync(Base.metadata.create_all)
        await session.commit()
    call = Logged("semantic", Route("vsk", "m"), "h", Measured((1, 1), 0.1, valid=False))
    await asyncio.to_thread(Booked(database, asyncio.get_running_loop(), 1, 10.0).record, call)
    async with database.session() as session:
        row = (await session.scalars(select(LLMCall))).one()
        found = (row.outcome, row.created_at is not None)
    await database.close()
    return found


def test_books_invalid_answer_as_invalid_json_with_time(tmp_path: Path) -> None:
    assert_that(
        asyncio.run(asyncio.wait_for(outcome_of_invalid_call(tmp_path), 30)),
        equal_to(("invalid_json", True)),
        "Call with an invalid answer is not booked as invalid json with its time",
    )


async def kinds(path: Path) -> list[str]:
    database = Database(f"sqlite+aiosqlite:///{path / 'k.db'}")
    async with database.session() as session:
        connection = await session.connection()
        await connection.run_sync(Base.metadata.create_all)
        await session.commit()
    ledger = Booked(database, asyncio.get_running_loop(), 1, 10.0)
    for spent, valid in (((3, 4), True), ((3, 4), False), ((0, 0), False)):
        call = Logged("semantic.f", Route("vsk", "m"), "h", Measured(spent, 0.1, valid=valid))
        await asyncio.to_thread(ledger.record, call)
    async with database.session() as session:
        rows = (await session.execute(select(LLMCall).order_by(LLMCall.id))).scalars().all()
        found = [row.outcome for row in rows]
    await database.close()
    return found


def test_writes_unavailable_for_a_call_without_tokens_and_invalid_json_for_a_rejected_one(
    tmp_path: Path,
) -> None:
    assert_that(
        asyncio.run(asyncio.wait_for(kinds(tmp_path), 30)),
        equal_to(["success", "invalid_json", "unavailable"]),
        "Ledger does not tell a valid, a rejected and an unavailable call apart",
    )
