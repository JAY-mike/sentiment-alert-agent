import argparse
import asyncio
from dataclasses import asdict

from app.database import SessionLocal
from app.logging_config import log_operational_alert
from app.models import AnalysisJob, Task, WorkflowRun
from app.services.analyzer import analyze_task
from app.services.stream_queue import RedisStreamQueue, get_stream_queue
from app.services.workflow_events import find_latest_run_for_task, record_workflow_event


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="运行 Redis Streams 舆情分析消费者。")
    parser.add_argument("--consumer", default="worker-1")
    parser.add_argument("--block-ms", type=int, default=1000)
    parser.add_argument("--once", action="store_true")
    return parser.parse_args()


async def process_job(queue: RedisStreamQueue, job_id: str) -> None:
    async with SessionLocal() as session:
        job = await session.get(AnalysisJob, job_id)
        if job is None or job.status == "completed":
            return

        task = await session.get(Task, job.task_id)
        if task is None:
            job.status = "failed"
            job.error_message = "task not found"
            await session.commit()
            await queue.send_to_dead_letter(job_id, job.error_message)
            return

        workflow_run = await session.get(WorkflowRun, job.id)

        job.attempts += 1
        job.status = "running"
        job.error_message = None
        await session.commit()

        try:
            run = await analyze_task(
                session,
                task,
                job.source,
                create_alerts=job.create_alerts,
                workflow_run=workflow_run,
            )
        except Exception as error:
            job.error_message = str(error)[:500]
            workflow_run = await find_latest_run_for_task(session, task.id)
            if workflow_run is not None:
                await record_workflow_event(
                    session,
                    workflow_run,
                    "async_job",
                    "async analysis attempt failed",
                    level="error",
                    data={
                        "job_id": job.id,
                        "attempt": job.attempts,
                        "error_type": type(error).__name__,
                        "error": str(error)[:500],
                    },
                )
            if job.attempts < job.max_attempts:
                job.status = "queued"
                await session.commit()
                await queue.enqueue(job.id)
            else:
                job.status = "failed"
                await session.commit()
                await queue.send_to_dead_letter(job.id, job.error_message)
                log_operational_alert(
                    "analysis_job_failed",
                    "analysis job exhausted retries",
                    correlation_id=job.id,
                    task_id=job.task_id,
                    stage="async_job",
                    event_data={"job_id": job.id, "attempts": job.attempts},
                )
            return

        job.status = "completed"
        job.result = asdict(run)
        workflow_run = await find_latest_run_for_task(session, task.id)
        if workflow_run is not None:
            await record_workflow_event(
                session,
                workflow_run,
                "async_job",
                "async analysis job completed",
                data={"job_id": job.id, "attempt": job.attempts},
            )
        await session.commit()


async def run_worker(consumer: str, block_ms: int, once: bool) -> None:
    queue = get_stream_queue()
    await queue.ensure_group()
    try:
        while True:
            messages = await queue.read(consumer, block_ms)
            if not messages and once:
                return
            for message_id, fields in messages:
                job_id = fields.get("job_id")
                if job_id:
                    await process_job(queue, job_id)
                await queue.acknowledge(message_id)
            if once:
                return
    finally:
        await queue.close()


if __name__ == "__main__":
    args = parse_args()
    asyncio.run(run_worker(args.consumer, args.block_ms, args.once))
