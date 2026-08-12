from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.database import get_db
from app.models import Alert
from app.schemas import AlertResponse

router = APIRouter(prefix="/alerts", tags=["alerts"])


@router.get("", response_model=list[AlertResponse])
async def list_alerts(db: AsyncSession = Depends(get_db)) -> list[Alert]:
    return list((await db.scalars(select(Alert).order_by(Alert.created_at.desc()))).all())


@router.post("/{alert_id}/read", response_model=AlertResponse)
async def mark_alert_read(alert_id: str, db: AsyncSession = Depends(get_db)) -> Alert:
    alert = await db.get(Alert, alert_id)
    if alert is None:
        raise HTTPException(status_code=404, detail="alert not found")
    alert.is_read = True
    await db.commit()
    await db.refresh(alert)
    return alert
