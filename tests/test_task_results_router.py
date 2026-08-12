import pytest
from fastapi import HTTPException
from sqlalchemy.ext.asyncio import async_sessionmaker

from app.database import create_database_engine
from app.models import Base, Result, Task
from app.routers.tasks import list_task_results


@pytest.mark.anyio
async def test_task_results_returns_only_the_requested_task_results() -> None:
    database_engine = create_database_engine("sqlite+aiosqlite:///:memory:")
    async with database_engine.begin() as connection:
        await connection.run_sync(Base.metadata.create_all)
    session_factory = async_sessionmaker(database_engine, expire_on_commit=False)

    async with session_factory() as session:
        task = Task(id="task-results", topic="Tesla")
        other_task = Task(id="other-task-results", topic="SpaceX")
        session.add_all((task, other_task))
        await session.flush()
        session.add_all(
            (
                Result(
                    id="result-for-task",
                    task_id=task.id,
                    source_url="https://example.com/tesla",
                    title="Tesla result",
                    content="Tesla article content.",
                    analysis={"risk_level": "low"},
                ),
                Result(
                    id="result-for-other-task",
                    task_id=other_task.id,
                    source_url="https://example.com/spacex",
                    title="SpaceX result",
                    content="SpaceX article content.",
                ),
            )
        )
        await session.commit()

        results = await list_task_results(task.id, db=session)

    assert [result.id for result in results] == ["result-for-task"]
    assert results[0].analysis == {"risk_level": "low"}
    await database_engine.dispose()


@pytest.mark.anyio
async def test_task_results_rejects_unknown_task() -> None:
    database_engine = create_database_engine("sqlite+aiosqlite:///:memory:")
    async with database_engine.begin() as connection:
        await connection.run_sync(Base.metadata.create_all)
    session_factory = async_sessionmaker(database_engine, expire_on_commit=False)

    async with session_factory() as session:
        with pytest.raises(HTTPException) as error:
            await list_task_results("missing-task", db=session)

    assert error.value.status_code == 404
    await database_engine.dispose()


@pytest.mark.anyio
async def test_task_results_applies_pagination() -> None:
    database_engine = create_database_engine("sqlite+aiosqlite:///:memory:")
    async with database_engine.begin() as connection:
        await connection.run_sync(Base.metadata.create_all)
    session_factory = async_sessionmaker(database_engine, expire_on_commit=False)

    async with session_factory() as session:
        task = Task(id="paginated-task", topic="Tesla")
        session.add(task)
        await session.flush()
        session.add_all(
            [
                Result(
                    id=f"page-result-{index}",
                    task_id=task.id,
                    source_url=f"https://example.com/{index}",
                    title=f"Result {index}",
                    content="Article content.",
                )
                for index in range(3)
            ]
        )
        await session.commit()

        results = await list_task_results(task.id, limit=1, offset=1, db=session)

    assert len(results) == 1
    assert results[0].id == "page-result-1"
    await database_engine.dispose()
