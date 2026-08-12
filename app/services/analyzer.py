from dataclasses import asdict, dataclass
from time import perf_counter

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import get_settings
from app.models import Alert, Result, Task, WorkflowRun
from app.models.base import utc_now
from app.services.fetcher import FixtureFetcher, GNewsFetcher, GoogleNewsRssFetcher
from app.services.email_notifications import queue_alert_emails
from app.services.response_planner import get_response_planner
from app.services.sentiment import analyze_with_fallback
from app.services.workflow_events import record_workflow_event as _record_event


@dataclass(frozen=True)
class AnalysisRun:
    workflow_run_id: str
    fetched_articles: int
    new_results: int
    created_alerts: int
    skipped_duplicates: int
    analyzer: str


async def _try_response_escalation(
    session: AsyncSession, run: WorkflowRun, result: Result
) -> None:
    analysis = result.analysis or {}
    if analysis.get("risk_level") != "high":
        return

    planner = get_response_planner()
    if planner is None:
        await _record_event(
            session,
            run,
            "response_escalation",
            "response model is not configured",
            data={"status": "skipped", "risk_level": "high"},
            result_id=result.id,
        )
        return

    started_at = perf_counter()
    try:
        plan = await planner.generate(result)
    except Exception as error:
        await _record_event(
            session,
            run,
            "response_escalation",
            "response model failed",
            level="error",
            data={
                "status": "failed",
                "error_type": type(error).__name__,
                "error": str(error)[:500],
            },
            duration_ms=int((perf_counter() - started_at) * 1000),
            result_id=result.id,
        )
        return

    updated_analysis = dict(analysis)
    updated_analysis["response_plan"] = asdict(plan)
    result.analysis = updated_analysis
    await session.flush()
    await _record_event(
        session,
        run,
        "response_escalation",
        "response plan generated",
        data={
            "status": "completed",
            "model": plan.model,
            "urgency": plan.urgency,
            "total_tokens": plan.total_tokens,
        },
        duration_ms=int((perf_counter() - started_at) * 1000),
        result_id=result.id,
    )


async def analyze_task(
    session: AsyncSession,
    task: Task,
    source: str = "fixture",
    *,
    create_alerts: bool = True,
    analyzer_mode: str = "auto",
    workflow_run: WorkflowRun | None = None,
) -> AnalysisRun:
    workflow = workflow_run or WorkflowRun(
        task_id=task.id, source=source, analyzer_mode=analyzer_mode
    )
    workflow.status = "running"
    workflow.error_message = None
    session.add(workflow)
    await session.flush()
    await _record_event(session, workflow, "workflow", "analysis run started", data={"source": source})

    try:
        max_age_hours = get_settings().news_max_age_hours
        if source == "fixture":
            fetcher = FixtureFetcher()
        elif source == "rss":
            fetcher = GoogleNewsRssFetcher(max_age_hours=max_age_hours)
        else:
            settings = get_settings()
            fetcher = GNewsFetcher(
                settings.gnews_api_key or "",
                settings.gnews_api_base_url,
                settings.gnews_max_results,
            )

        fetch_started_at = perf_counter()
        articles = await fetcher.fetch(task.topic)
        workflow.fetched_articles = len(articles)
        await _record_event(
            session,
            workflow,
            "fetch",
            "news fetch completed",
            data={"count": len(articles), "source": source},
            duration_ms=int((perf_counter() - fetch_started_at) * 1000),
        )

        analyzer_names: set[str] = set()
        for article in articles:
            existing = await session.scalar(
                select(Result.id).where(
                    Result.task_id == task.id, Result.source_url == article.source_url
                )
            )
            if existing:
                await _record_event(
                    session,
                    workflow,
                    "deduplication",
                    "duplicate article skipped",
                    data={"source_url": article.source_url},
                )
                continue

            analysis_started_at = perf_counter()
            analysis = await analyze_with_fallback(
                article.title, article.content, force_rules=analyzer_mode == "rules"
            )
            analyzer_names.add(analysis.analyzer)
            result = Result(
                task_id=task.id,
                source_url=article.source_url,
                title=article.title,
                content=article.content,
                analysis={
                    "sentiment": analysis.sentiment,
                    "risk_level": analysis.risk_level,
                    "should_alert": analysis.should_alert,
                    "summary": analysis.summary,
                    "evidence": analysis.evidence,
                    "analyzer": analysis.analyzer,
                    "fallback_reason": analysis.fallback_reason,
                    "total_tokens": analysis.total_tokens,
                },
            )
            session.add(result)
            await session.flush()
            workflow.new_results += 1
            await _record_event(
                session,
                workflow,
                "triage",
                "risk triage completed",
                data={
                    "risk_level": analysis.risk_level,
                    "analyzer": analysis.analyzer,
                    "model": get_settings().llm_model if analysis.analyzer == "llm" else None,
                    "total_tokens": analysis.total_tokens,
                    "fallback_reason": analysis.fallback_reason,
                },
                duration_ms=int((perf_counter() - analysis_started_at) * 1000),
                result_id=result.id,
            )

            if create_alerts and analysis.should_alert:
                session.add(
                    Alert(
                        result_id=result.id,
                        risk_level=analysis.risk_level,
                        summary=analysis.summary,
                        evidence=analysis.evidence,
                    )
                )
                workflow.created_alerts += 1
                await _record_event(
                    session,
                    workflow,
                    "alert",
                    "evidence-backed alert created",
                    data={"risk_level": analysis.risk_level},
                    result_id=result.id,
                )

            await _try_response_escalation(session, workflow, result)

            if create_alerts and analysis.should_alert and analysis.risk_level == "high":
                await queue_alert_emails(session, workflow, result)

        workflow.status = "completed"
        workflow.completed_at = utc_now()
        await _record_event(
            session,
            workflow,
            "workflow",
            "analysis run completed",
            data={"new_results": workflow.new_results, "created_alerts": workflow.created_alerts},
        )
        await session.commit()
    except Exception as error:
        workflow.status = "failed"
        workflow.error_message = str(error)[:500]
        workflow.completed_at = utc_now()
        await _record_event(
            session,
            workflow,
            "workflow",
            "analysis run failed",
            level="error",
            data={"error_type": type(error).__name__, "error": str(error)[:500]},
        )
        await session.commit()
        raise

    return AnalysisRun(
        workflow_run_id=workflow.id,
        fetched_articles=workflow.fetched_articles,
        new_results=workflow.new_results,
        created_alerts=workflow.created_alerts,
        skipped_duplicates=workflow.fetched_articles - workflow.new_results,
        analyzer=", ".join(sorted(analyzer_names)) or "not_run",
    )
