from contextlib import asynccontextmanager

from fastapi import FastAPI

from app.config import get_settings
from app.database import close_db, init_db
from app.logging_config import configure_application_logging
from app.routers import agents, alerts, analysis_jobs, judges, monitoring, notifications, tasks, workflows

configure_application_logging(get_settings().log_level)


@asynccontextmanager
async def lifespan(_: FastAPI):
    await init_db()
    yield
    await close_db()


app = FastAPI(title="AI Sentiment Alert Service", lifespan=lifespan)
app.include_router(tasks.router)
app.include_router(analysis_jobs.router)
app.include_router(judges.router)
app.include_router(workflows.router)
app.include_router(alerts.router)
app.include_router(agents.router)
app.include_router(notifications.router)
app.include_router(monitoring.router)


@app.get("/health")
async def health_check() -> dict[str, str]:
    return {"status": "ok"}
