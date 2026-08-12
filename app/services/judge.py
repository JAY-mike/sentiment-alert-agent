import json
from dataclasses import dataclass
from typing import Literal

import httpx
from pydantic import BaseModel, Field

from app.config import get_settings
from app.models import Result


class JudgePayload(BaseModel):
    verdict: Literal["pass", "needs_review"]
    decision_score: int = Field(ge=1, le=5)
    evidence_score: int = Field(ge=1, le=5)
    reasoning: str = Field(min_length=1, max_length=500)


@dataclass(frozen=True)
class JudgeVerdict:
    verdict: str
    decision_score: int
    evidence_score: int
    evidence_is_exact: bool
    reasoning: str
    judge_model: str
    total_tokens: int | None


class LlmJudge:
    def __init__(self, base_url: str, api_key: str, model: str) -> None:
        self.base_url = base_url.rstrip("/")
        self.api_key = api_key
        self.model = model

    async def judge(self, result: Result) -> JudgeVerdict:
        analysis = result.analysis or {}
        source = f"TITLE: {result.title}\nCONTENT: {result.content}"
        evidence = str(analysis.get("evidence") or "")
        evidence_is_exact = bool(evidence) and evidence in source
        payload = {
            "model": self.model,
            "response_format": {"type": "json_object"},
            "messages": [
                {
                    "role": "system",
                    "content": (
                        "You are an evaluation assistant, not a source of truth. Review a Chinese or "
                        "English reputation-risk prediction against the supplied article. Return JSON only "
                        "with verdict (pass or needs_review), decision_score (1-5), evidence_score (1-5), "
                        "and reasoning. Do not invent article facts."
                    ),
                },
                {
                    "role": "user",
                    "content": json.dumps(
                        {"source": source, "prediction": analysis}, ensure_ascii=False
                    ),
                },
            ],
            "temperature": 0,
        }
        headers = {"Authorization": f"Bearer {self.api_key}"}
        async with httpx.AsyncClient(timeout=20.0) as client:
            response = await client.post(
                f"{self.base_url}/chat/completions", json=payload, headers=headers
            )
            response.raise_for_status()
        response_json = response.json()
        content = response_json["choices"][0]["message"]["content"]
        return self._parse(
            content,
            evidence_is_exact,
            total_tokens=response_json.get("usage", {}).get("total_tokens"),
        )

    def _parse(
        self,
        content: str,
        evidence_is_exact: bool,
        total_tokens: int | None = None,
    ) -> JudgeVerdict:
        payload = JudgePayload.model_validate(json.loads(content))
        return JudgeVerdict(
            **payload.model_dump(),
            evidence_is_exact=evidence_is_exact,
            judge_model=self.model,
            total_tokens=total_tokens,
        )


def get_judge() -> LlmJudge:
    settings = get_settings()
    model = settings.judge_model or settings.llm_model
    if not all((settings.llm_base_url, settings.llm_api_key, model)):
        raise RuntimeError("LLM Judge requires LLM_BASE_URL, LLM_API_KEY, and JUDGE_MODEL or LLM_MODEL")
    return LlmJudge(settings.llm_base_url, settings.llm_api_key, model)
