from collections.abc import Mapping

from redis.asyncio import Redis
from redis.exceptions import ResponseError

from app.config import get_settings


class RedisStreamQueue:
    def __init__(self, redis_url: str, stream: str, group: str) -> None:
        self.client = Redis.from_url(redis_url, decode_responses=True)
        self.stream = stream
        self.group = group

    async def enqueue(self, job_id: str) -> None:
        await self.client.xadd(self.stream, {"job_id": job_id})

    async def ensure_group(self) -> None:
        try:
            await self.client.xgroup_create(self.stream, self.group, id="0", mkstream=True)
        except ResponseError as error:
            if "BUSYGROUP" not in str(error):
                raise

    async def read(self, consumer: str, block_ms: int) -> list[tuple[str, Mapping[str, str]]]:
        messages = await self.client.xreadgroup(
            self.group,
            consumer,
            {self.stream: ">"},
            count=1,
            block=block_ms,
        )
        return [
            (message_id, fields)
            for _, stream_messages in messages
            for message_id, fields in stream_messages
        ]

    async def acknowledge(self, message_id: str) -> None:
        await self.client.xack(self.stream, self.group, message_id)

    async def send_to_dead_letter(self, job_id: str, error_message: str) -> None:
        await self.client.xadd(
            f"{self.stream}:dead_letter",
            {"job_id": job_id, "error": error_message[:500]},
        )

    async def close(self) -> None:
        await self.client.aclose()


def get_stream_queue() -> RedisStreamQueue:
    settings = get_settings()
    if not settings.redis_url:
        raise RuntimeError("REDIS_URL is not configured")
    return RedisStreamQueue(
        settings.redis_url,
        settings.redis_analysis_stream,
        settings.redis_consumer_group,
    )
