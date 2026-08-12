import pytest
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import async_sessionmaker

from app.database import create_database_engine
from app.models import Base
from app.models.result import Result


@pytest.mark.anyio
async def test_all_core_tables_can_be_created() -> None:
    engine = create_database_engine("sqlite+aiosqlite:///:memory:")

    async with engine.begin() as connection:
        await connection.run_sync(Base.metadata.create_all)

    assert {
        "tasks",
        "results",
        "alerts",
        "agent_traces",
        "agent_steps",
        "analysis_jobs",
    } <= set(
        Base.metadata.tables
    )
    await engine.dispose()


@pytest.mark.anyio
async def test_sqlite_rejects_a_result_with_a_missing_task() -> None:
    engine = create_database_engine("sqlite+aiosqlite:///:memory:")
    async with engine.begin() as connection:
        await connection.run_sync(Base.metadata.create_all)

    session_factory = async_sessionmaker(engine, expire_on_commit=False)
    async with session_factory() as session:
        session.add(
            Result(
                task_id="missing-task",
                source_url="https://example.com/missing-task",
                title="Invalid result",
                content="This should fail because its task does not exist.",
            )
        )
        with pytest.raises(IntegrityError):
            await session.commit()

    await engine.dispose()
