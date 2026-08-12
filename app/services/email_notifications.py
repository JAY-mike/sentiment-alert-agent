import asyncio
import smtplib
from datetime import timedelta
from email.message import EmailMessage

from sqlalchemy import and_, or_, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import get_settings
from app.logging_config import log_operational_alert
from app.models import NotificationDelivery, Result, WorkflowRun
from app.models.base import utc_now
from app.services.workflow_events import record_workflow_event


def configured_recipients() -> list[str]:
    value = get_settings().email_to or ""
    return [item.strip() for item in value.replace(";", ",").split(",") if item.strip()]


def email_is_configured() -> bool:
    settings = get_settings()
    return bool(settings.email_smtp_host and settings.email_from and configured_recipients())


def build_alert_email(result: Result) -> tuple[str, str]:
    analysis = result.analysis or {}
    subject = f"[舆情高风险告警] {result.title[:450]}"
    lines = [
        "检测到一条高风险舆情，请及时复核。",
        "",
        f"标题：{result.title}",
        f"风险等级：{analysis.get('risk_level', 'high')}",
        f"摘要：{analysis.get('summary', '')}",
        f"证据：{analysis.get('evidence', '')}",
        f"来源：{result.source_url}",
    ]
    response_plan = analysis.get("response_plan")
    if response_plan:
        lines.extend(
            [
                "",
                "建议处置：",
                response_plan.get("user_message", ""),
                *[f"- {action}" for action in response_plan.get("recommended_actions", [])],
            ]
        )
    return subject, "\n".join(lines)


async def queue_alert_emails(
    session: AsyncSession, run: WorkflowRun, result: Result
) -> int:
    """为高风险结果创建幂等的邮件 outbox 记录，不执行网络发送。"""
    if not email_is_configured():
        await record_workflow_event(
            session,
            run,
            "notification",
            "email notification skipped",
            data={"channel": "email", "status": "skipped", "reason": "smtp_not_configured"},
            result_id=result.id,
        )
        return 0

    subject, body = build_alert_email(result)
    created = 0
    for recipient in configured_recipients():
        existing = await session.scalar(
            select(NotificationDelivery).where(
                NotificationDelivery.result_id == result.id,
                NotificationDelivery.channel == "email",
                NotificationDelivery.recipient == recipient,
            )
        )
        if existing is not None:
            continue
        delivery = NotificationDelivery(
            workflow_run_id=run.id,
            result_id=result.id,
            channel="email",
            recipient=recipient,
            subject=subject,
            body=body,
            max_attempts=get_settings().notification_max_attempts,
            next_attempt_at=utc_now(),
        )
        session.add(delivery)
        await session.flush()
        created += 1
        await record_workflow_event(
            session,
            run,
            "notification",
            "email notification queued",
            data={
                "channel": "email",
                "status": "pending",
                "delivery_id": delivery.id,
                "recipient": recipient,
            },
            result_id=result.id,
        )
    return created


def _send_email_sync(delivery: NotificationDelivery) -> None:
    settings = get_settings()
    message = EmailMessage()
    message["From"] = settings.email_from
    message["To"] = delivery.recipient
    message["Subject"] = delivery.subject
    message.set_content(delivery.body)
    with smtplib.SMTP(settings.email_smtp_host, settings.email_smtp_port, timeout=20) as client:
        if settings.email_use_tls:
            client.starttls()
        if settings.email_smtp_username and settings.email_smtp_password:
            client.login(settings.email_smtp_username, settings.email_smtp_password)
        client.send_message(message)


async def send_email(delivery: NotificationDelivery) -> None:
    await asyncio.to_thread(_send_email_sync, delivery)


async def process_email_delivery(session: AsyncSession, delivery_id: str) -> NotificationDelivery | None:
    delivery = await session.get(NotificationDelivery, delivery_id)
    if delivery is None:
        return delivery
    now = utc_now()
    settings = get_settings()
    claim_filter = or_(
        and_(
            NotificationDelivery.status == "pending",
            or_(
                NotificationDelivery.next_attempt_at.is_(None),
                NotificationDelivery.next_attempt_at <= now,
            ),
        ),
        and_(
            NotificationDelivery.status == "sending",
            or_(
                NotificationDelivery.locked_until.is_(None),
                NotificationDelivery.locked_until <= now,
            ),
        ),
    )
    claimed = await session.execute(
        update(NotificationDelivery)
        .where(NotificationDelivery.id == delivery_id, claim_filter)
        .values(
            status="sending",
            attempts=NotificationDelivery.attempts + 1,
            error_message=None,
            locked_until=now + timedelta(seconds=settings.notification_lock_seconds),
        )
        .execution_options(synchronize_session=False)
    )
    if claimed.rowcount != 1:
        await session.rollback()
        return await session.get(NotificationDelivery, delivery_id)
    await session.commit()
    await session.refresh(delivery)
    try:
        await send_email(delivery)
    except Exception as error:
        delivery.error_message = str(error)[:500]
        delivery.status = "pending" if delivery.attempts < delivery.max_attempts else "failed"
        delivery.locked_until = None
        if delivery.status == "pending":
            delay = settings.notification_retry_base_seconds * (2 ** max(delivery.attempts - 1, 0))
            delivery.next_attempt_at = utc_now() + timedelta(seconds=delay)
        else:
            delivery.next_attempt_at = None
        await session.commit()
        run = await session.get(WorkflowRun, delivery.workflow_run_id)
        if delivery.status == "failed":
            log_operational_alert(
                "notification_delivery_failed",
                "notification delivery exhausted retries",
                correlation_id=delivery.workflow_run_id,
                task_id=run.task_id if run is not None else None,
                stage="notification",
                event_data={"delivery_id": delivery.id, "attempts": delivery.attempts},
            )
        if run is not None:
            await record_workflow_event(
                session,
                run,
                "notification",
                "email notification retry scheduled" if delivery.status == "pending" else "email notification failed",
                level="error",
                data={
                    "channel": "email",
                    "status": delivery.status,
                    "delivery_id": delivery.id,
                    "attempt": delivery.attempts,
                    "error_type": type(error).__name__,
                    "error": str(error)[:500],
                },
                result_id=delivery.result_id,
            )
            await session.commit()
        return delivery

    delivery.status = "sent"
    delivery.sent_at = utc_now()
    delivery.locked_until = None
    delivery.next_attempt_at = None
    await session.commit()
    run = await session.get(WorkflowRun, delivery.workflow_run_id)
    if run is not None:
        await record_workflow_event(
            session,
            run,
            "notification",
            "email notification sent",
            data={"channel": "email", "status": "sent", "delivery_id": delivery.id, "attempt": delivery.attempts},
            result_id=delivery.result_id,
        )
        await session.commit()
    return delivery
