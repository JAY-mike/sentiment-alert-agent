import argparse
import asyncio
from datetime import datetime, timezone

from sqlalchemy import or_, select

from app.database import SessionLocal
from app.models import NotificationDelivery
from app.services.email_notifications import process_email_delivery


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="运行邮件通知投递 worker。")
    parser.add_argument("--batch-size", type=int, default=20)
    parser.add_argument("--interval-seconds", type=float, default=5.0)
    parser.add_argument("--once", action="store_true")
    return parser.parse_args()


async def process_pending_deliveries(batch_size: int) -> int:
    async with SessionLocal() as session:
        delivery_ids = list(
            (
                await session.scalars(
                    select(NotificationDelivery.id)
                    .where(
                        or_(
                            NotificationDelivery.status == "pending",
                            (
                                NotificationDelivery.status == "sending"
                            )
                            & or_(
                                NotificationDelivery.locked_until.is_(None),
                                NotificationDelivery.locked_until <= datetime.now(timezone.utc),
                            ),
                        ),
                        or_(
                            NotificationDelivery.next_attempt_at.is_(None),
                            NotificationDelivery.next_attempt_at <= datetime.now(timezone.utc),
                        ),
                    )
                    .order_by(NotificationDelivery.created_at.asc())
                    .limit(batch_size)
                )
            ).all()
        )
        for delivery_id in delivery_ids:
            await process_email_delivery(session, delivery_id)
        return len(delivery_ids)


async def run_worker(batch_size: int, interval_seconds: float, once: bool) -> None:
    while True:
        processed = await process_pending_deliveries(batch_size)
        if once:
            return
        if processed == 0:
            await asyncio.sleep(interval_seconds)


if __name__ == "__main__":
    args = parse_args()
    asyncio.run(run_worker(args.batch_size, args.interval_seconds, args.once))
