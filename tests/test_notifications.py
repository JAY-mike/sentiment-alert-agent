import asyncio
from collections.abc import AsyncIterator
from datetime import timedelta

import httpx
import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.database import create_database_engine, get_db
from app.main import app
from app.models import Base, NotificationDelivery, Result, Task, WorkflowEvent, WorkflowRun
from app.models.base import utc_now
from app.services.analyzer import analyze_task
from scripts.run_notification_worker import process_pending_deliveries


async def create_delivery_fixture(session: AsyncSession, *, max_attempts: int = 3) -> NotificationDelivery:
    task = Task(topic="Tesla safety")
    session.add(task)
    await session.flush()
    run = WorkflowRun(task_id=task.id, source="fixture", analyzer_mode="rules", status="completed")
    result = Result(
        task_id=task.id,
        source_url="https://example.com/notification",
        title="Safety recall",
        content="A safety recall was announced.",
        analysis={"risk_level": "high"},
    )
    session.add_all([run, result])
    await session.flush()
    delivery = NotificationDelivery(
        workflow_run_id=run.id,
        result_id=result.id,
        recipient="reviewer@example.com",
        subject="High risk",
        body="Review the alert.",
        max_attempts=max_attempts,
    )
    session.add(delivery)
    await session.commit()
    return delivery


@pytest.mark.anyio
async def test_high_risk_analysis_creates_email_outbox(monkeypatch: pytest.MonkeyPatch) -> None:
    from app.services import analyzer as analyzer_module
    from app.services import email_notifications
    from app.services.sentiment import SentimentAnalysis

    class OneArticleFetcher:
        async def fetch(self, _topic: str):
            from app.services.fetcher import NewsArticle

            return [
                NewsArticle(
                    "Safety recall", "https://example.com/high-risk", "A safety recall was announced."
                )
            ]

    async def fake_analysis(_title: str, _content: str, **_: object) -> SentimentAnalysis:
        return SentimentAnalysis(
            sentiment="negative",
            risk_level="high",
            should_alert=True,
            summary="Recall requires review.",
            evidence="A safety recall was announced.",
        )

    monkeypatch.setattr(analyzer_module, "FixtureFetcher", OneArticleFetcher)
    monkeypatch.setattr(analyzer_module, "analyze_with_fallback", fake_analysis)
    monkeypatch.setattr(analyzer_module, "get_response_planner", lambda: None)
    monkeypatch.setattr(email_notifications, "email_is_configured", lambda: True)
    monkeypatch.setattr(email_notifications, "configured_recipients", lambda: ["reviewer@example.com"])
    database_engine = create_database_engine("sqlite+aiosqlite:///:memory:")
    async with database_engine.begin() as connection:
        await connection.run_sync(Base.metadata.create_all)
    session_factory = async_sessionmaker(database_engine, expire_on_commit=False)

    async with session_factory() as session:
        task = Task(topic="Tesla")
        session.add(task)
        await session.commit()
        run = await analyze_task(session, task)
        deliveries = list((await session.scalars(select(NotificationDelivery))).all())
        events = list(
            (
                await session.scalars(
                    select(WorkflowEvent).where(WorkflowEvent.run_id == run.workflow_run_id)
                )
            ).all()
        )

    assert len(deliveries) == 1
    assert deliveries[0].status == "pending"
    assert deliveries[0].workflow_run_id == run.workflow_run_id
    assert any(event.message == "email notification queued" for event in events)
    await database_engine.dispose()


@pytest.mark.anyio
async def test_medium_risk_analysis_does_not_create_email_outbox(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from app.services import analyzer as analyzer_module
    from app.services import email_notifications
    from app.services.sentiment import SentimentAnalysis

    class OneArticleFetcher:
        async def fetch(self, _topic: str):
            from app.services.fetcher import NewsArticle

            return [NewsArticle("Neutral news", "https://example.com/medium", "Routine update.")]

    async def fake_analysis(_title: str, _content: str, **_: object) -> SentimentAnalysis:
        return SentimentAnalysis(
            sentiment="neutral",
            risk_level="medium",
            should_alert=True,
            summary="Review normally.",
            evidence="Routine update.",
        )

    monkeypatch.setattr(analyzer_module, "FixtureFetcher", OneArticleFetcher)
    monkeypatch.setattr(analyzer_module, "analyze_with_fallback", fake_analysis)
    monkeypatch.setattr(email_notifications, "email_is_configured", lambda: True)
    database_engine = create_database_engine("sqlite+aiosqlite:///:memory:")
    async with database_engine.begin() as connection:
        await connection.run_sync(Base.metadata.create_all)
    session_factory = async_sessionmaker(database_engine, expire_on_commit=False)

    async with session_factory() as session:
        task = Task(topic="Tesla")
        session.add(task)
        await session.commit()
        await analyze_task(session, task)
        deliveries = list((await session.scalars(select(NotificationDelivery))).all())

    assert deliveries == []
    await database_engine.dispose()


@pytest.mark.anyio
async def test_email_delivery_marks_sent_and_records_event(monkeypatch: pytest.MonkeyPatch) -> None:
    from app.services import email_notifications

    async def fake_send(_delivery: NotificationDelivery) -> None:
        return None

    monkeypatch.setattr(email_notifications, "send_email", fake_send)
    database_engine = create_database_engine("sqlite+aiosqlite:///:memory:")
    async with database_engine.begin() as connection:
        await connection.run_sync(Base.metadata.create_all)
    session_factory = async_sessionmaker(database_engine, expire_on_commit=False)

    async with session_factory() as session:
        delivery = await create_delivery_fixture(session)
        sent = await email_notifications.process_email_delivery(session, delivery.id)
        events = list(
            (
                await session.scalars(
                    select(WorkflowEvent).where(WorkflowEvent.run_id == delivery.workflow_run_id)
                )
            ).all()
        )

    assert sent is not None
    assert sent.status == "sent"
    assert sent.attempts == 1
    assert sent.sent_at is not None
    assert any(event.message == "email notification sent" for event in events)
    await database_engine.dispose()


@pytest.mark.anyio
async def test_email_delivery_retries_then_fails(monkeypatch: pytest.MonkeyPatch) -> None:
    from app.services import email_notifications

    async def fake_send(_delivery: NotificationDelivery) -> None:
        raise RuntimeError("smtp unavailable")

    monkeypatch.setattr(email_notifications, "send_email", fake_send)
    database_engine = create_database_engine("sqlite+aiosqlite:///:memory:")
    async with database_engine.begin() as connection:
        await connection.run_sync(Base.metadata.create_all)
    session_factory = async_sessionmaker(database_engine, expire_on_commit=False)

    async with session_factory() as session:
        delivery = await create_delivery_fixture(session, max_attempts=2)
        first_attempt = await email_notifications.process_email_delivery(session, delivery.id)
        assert first_attempt is not None
        assert first_attempt.status == "pending"
        assert first_attempt.attempts == 1
        first_attempt.next_attempt_at = utc_now() - timedelta(seconds=1)
        await session.commit()
        second_attempt = await email_notifications.process_email_delivery(session, delivery.id)
        events = list(
            (
                await session.scalars(
                    select(WorkflowEvent).where(WorkflowEvent.run_id == delivery.workflow_run_id)
                )
            ).all()
        )

    assert second_attempt is not None
    assert second_attempt.status == "failed"
    assert second_attempt.attempts == 2
    assert any(event.message == "email notification retry scheduled" for event in events)
    assert any(event.message == "email notification failed" for event in events)
    await database_engine.dispose()


@pytest.mark.anyio
async def test_email_retry_uses_backoff_and_cannot_be_claimed_early(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from app.services import email_notifications

    async def fake_send(_delivery: NotificationDelivery) -> None:
        raise RuntimeError("smtp unavailable")

    monkeypatch.setattr(email_notifications, "send_email", fake_send)
    database_engine = create_database_engine("sqlite+aiosqlite:///:memory:")
    async with database_engine.begin() as connection:
        await connection.run_sync(Base.metadata.create_all)
    session_factory = async_sessionmaker(database_engine, expire_on_commit=False)

    async with session_factory() as session:
        delivery = await create_delivery_fixture(session)
        retried = await email_notifications.process_email_delivery(session, delivery.id)
        immediate_claim = await email_notifications.process_email_delivery(session, delivery.id)

    assert retried is not None
    assert retried.status == "pending"
    assert retried.next_attempt_at is not None
    assert retried.next_attempt_at is not None
    assert immediate_claim is not None
    assert immediate_claim.attempts == 1
    await database_engine.dispose()


@pytest.mark.anyio
async def test_email_delivery_claim_prevents_parallel_send(
    monkeypatch: pytest.MonkeyPatch, tmp_path
) -> None:
    from app.services import email_notifications

    started = asyncio.Event()
    release = asyncio.Event()
    sent_count = 0

    async def blocked_send(_delivery: NotificationDelivery) -> None:
        nonlocal sent_count
        sent_count += 1
        started.set()
        await release.wait()

    monkeypatch.setattr(email_notifications, "send_email", blocked_send)
    database_engine = create_database_engine(
        f"sqlite+aiosqlite:///{tmp_path / 'notification-lock-test.db'}"
    )
    async with database_engine.begin() as connection:
        await connection.run_sync(Base.metadata.create_all)
    session_factory = async_sessionmaker(database_engine, expire_on_commit=False)

    async with session_factory() as session:
        delivery = await create_delivery_fixture(session)

    async with session_factory() as first_session, session_factory() as second_session:
        first = asyncio.create_task(email_notifications.process_email_delivery(first_session, delivery.id))
        await started.wait()
        second = await email_notifications.process_email_delivery(second_session, delivery.id)
        release.set()
        await first

    assert sent_count == 1
    assert second is not None
    assert second.status == "sending"
    await database_engine.dispose()


@pytest.mark.anyio
async def test_notification_worker_recovers_interrupted_sending_delivery(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from app.services import email_notifications
    from scripts import run_notification_worker

    async def fake_send(_delivery: NotificationDelivery) -> None:
        return None

    monkeypatch.setattr(email_notifications, "send_email", fake_send)
    database_engine = create_database_engine("sqlite+aiosqlite:///:memory:")
    async with database_engine.begin() as connection:
        await connection.run_sync(Base.metadata.create_all)
    session_factory = async_sessionmaker(database_engine, expire_on_commit=False)
    monkeypatch.setattr(run_notification_worker, "SessionLocal", session_factory)

    async with session_factory() as session:
        delivery = await create_delivery_fixture(session)
        delivery.status = "sending"
        await session.commit()

    processed = await process_pending_deliveries(batch_size=10)
    async with session_factory() as session:
        recovered = await session.get(NotificationDelivery, delivery.id)

    assert processed == 1
    assert recovered is not None
    assert recovered.status == "sent"
    assert recovered.attempts == 1
    await database_engine.dispose()


@pytest.mark.anyio
async def test_notification_api_lists_delivery() -> None:
    database_engine = create_database_engine("sqlite+aiosqlite:///:memory:")
    async with database_engine.begin() as connection:
        await connection.run_sync(Base.metadata.create_all)
    session_factory = async_sessionmaker(database_engine, expire_on_commit=False)

    async def override_get_db() -> AsyncIterator[AsyncSession]:
        async with session_factory() as session:
            yield session

    async with session_factory() as session:
        delivery = await create_delivery_fixture(session)
    app.dependency_overrides[get_db] = override_get_db
    try:
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app), base_url="http://testserver"
        ) as client:
            response = await client.get("/notifications")
            detail_response = await client.get(f"/notifications/{delivery.id}")

        assert response.status_code == 200
        assert response.json()[0]["id"] == delivery.id
        assert detail_response.status_code == 200
        assert detail_response.json()["workflow_run_id"] == delivery.workflow_run_id
    finally:
        app.dependency_overrides.clear()
        await database_engine.dispose()
