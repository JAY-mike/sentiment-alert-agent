import json
from dataclasses import dataclass
from typing import Literal

import httpx
from pydantic import BaseModel, Field

from app.config import get_settings
from app.models import Result


class ResponsePlanPayload(BaseModel):
    urgency: Literal["low", "medium", "high"]
    recommended_actions: list[str] = Field(min_length=1, max_length=5)
    user_message: str = Field(min_length=1, max_length=500)
    rationale: str = Field(min_length=1, max_length=500)


@dataclass(frozen=True)
class ResponsePlan:
    urgency: str
    recommended_actions: list[str]
    user_message: str
    rationale: str
    model: str
    total_tokens: int | None


class ResponsePlanner:
    def __init__(self, base_url: str, api_key: str, model: str) -> None:
        self.base_url = base_url.rstrip("/")
        self.api_key = api_key
        self.model = model

    async def generate(self, result: Result) -> ResponsePlan:
        analysis = result.analysis or {}
        source = f"TITLE: {result.title}\nCONTENT: {result.content[:6000]}"
        payload = {
            "model": self.model,
            "response_format": {"type": "json_object"},
            "messages": [
                {
                    "role": "system",
                    "content": (
                        "You are a senior reputation-risk response planner. Review the supplied "
                        "Chinese or English article and existing risk analysis. Return JSON only "
                        "with urgency, recommended_actions, user_message, and rationale. Do not "
                        "invent facts, assign blame, or claim that an action was taken."
                    ),
                },
                {"role": "user", "content": json.dumps({"source": source, "analysis": analysis}, ensure_ascii=False)},
            ],
            "temperature": 0,
        }
        async with httpx.AsyncClient(timeout=30.0) as client:
            response = await client.post(
                f"{self.base_url}/chat/completions",
                json=payload,
                headers={"Authorization": f"Bearer {self.api_key}"},
            )
            response.raise_for_status()
        content = response.json()["choices"][0]["message"]["content"]
        parsed = ResponsePlanPayload.model_validate(json.loads(content))
        return ResponsePlan(
            **parsed.model_dump(),
            model=self.model,
            total_tokens=response.json().get("usage", {}).get("total_tokens"),
        )


def get_response_planner() -> ResponsePlanner | None:
    settings = get_settings()
    if not all((settings.llm_base_url, settings.llm_api_key, settings.response_model)):
        return None
    return ResponsePlanner(settings.llm_base_url, settings.llm_api_key, settings.response_model)
