from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.database import get_db
from app.models import NotificationDelivery
from app.schemas import NotificationDeliveryResponse

router = APIRouter(prefix="/notifications", tags=["notifications"])


@router.get("", response_model=list[NotificationDeliveryResponse])
async def list_notifications(db: AsyncSession = Depends(get_db)) -> list[NotificationDelivery]:
    return list((await db.scalars(select(NotificationDelivery).order_by(NotificationDelivery.created_at.desc()))).all())


@router.get("/{delivery_id}", response_model=NotificationDeliveryResponse)
async def get_notification(delivery_id: str, db: AsyncSession = Depends(get_db)) -> NotificationDelivery:
    delivery = await db.get(NotificationDelivery, delivery_id)
    if delivery is None:
        raise HTTPException(status_code=404, detail="notification delivery not found")
    return delivery

