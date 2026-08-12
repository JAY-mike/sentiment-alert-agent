from dataclasses import dataclass, replace
import json
import re
from typing import Literal

import httpx
from pydantic import BaseModel, Field

from app.config import get_settings


NEGATIVE_TERMS = {
    "fraud": 3,
    "investigation": 3,
    "recall": 3,
    "lawsuit": 2,
    "crash": 2,
    "data breach": 3,
    "protest": 2,
    "delay": 1,
    "complaint": 1,
    "decline": 1,
    "fraudulent": 3,
    "诈骗": 3,
    "欺诈": 3,
    "调查": 3,
    "召回": 3,
    "诉讼": 2,
    "撞车": 2,
    "事故": 2,
    "数据泄露": 3,
    "抗议": 2,
    "延迟": 1,
    "投诉": 1,
    "下滑": 1,
}


@dataclass(frozen=True)
class SentimentAnalysis:
    sentiment: str
    risk_level: str
    should_alert: bool
    summary: str
    evidence: str
    analyzer: str = "rule_based"
    fallback_reason: str | None = None
    total_tokens: int | None = None


class LlmAnalysisPayload(BaseModel):
    sentiment: Literal["negative", "neutral", "positive"]
    risk_level: Literal["low", "medium", "high"]
    should_alert: bool
    summary: str = Field(min_length=1, max_length=500)
    evidence: str = Field(min_length=1, max_length=500)


class RuleBasedSentimentAnalyzer:
    """当 LLM 不可用或输出无效时使用的确定性降级方案。"""

    def analyze(self, title: str, content: str) -> SentimentAnalysis:
        text = f"{title} {content}".lower()
        matched_terms = [term for term in NEGATIVE_TERMS if term in text]
        score = sum(NEGATIVE_TERMS[term] for term in matched_terms)
        evidence = self._evidence(title, content, matched_terms)

        if score >= 3:
            risk_level = "high"
        elif score >= 1:
            risk_level = "medium"
        else:
            risk_level = "low"

        return SentimentAnalysis(
            sentiment="negative" if score else "neutral",
            risk_level=risk_level,
            should_alert=risk_level in {"high", "medium"},
            summary=f"命中风险词：{', '.join(matched_terms) or '无'}。",
            evidence=evidence,
        )

    @staticmethod
    def _evidence(title: str, content: str, terms: list[str]) -> str:
        if not terms:
            return title
        if any(term in title.lower() for term in terms):
            return title
        for sentence in re.split(r"(?<=[.!?。！？])\s*", content):
            if any(term in sentence.lower() for term in terms):
                return sentence[:500]
        return title


class OpenAICompatibleSentimentAnalyzer:
    def __init__(self, base_url: str, api_key: str, model: str) -> None:
        self.base_url = base_url.rstrip("/")
        self.api_key = api_key
        self.model = model

    async def analyze(self, title: str, content: str) -> SentimentAnalysis:
        source = f"TITLE: {title}\nCONTENT: {content[:6000]}"
        payload = {
            "model": self.model,
            "response_format": {"type": "json_object"},
            "messages": [
                {
                    "role": "system",
                    "content": (
                        "Assess reputation risk in either Chinese or English. Return JSON only with "
                        "sentiment, risk_level, should_alert, summary, and evidence. evidence must be "
                        "an exact substring from the supplied source."
                    ),
                },
                {"role": "user", "content": source},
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
        content_json = response_json["choices"][0]["message"]["content"]
        return self._parse_content(
            content_json,
            source,
            total_tokens=response_json.get("usage", {}).get("total_tokens"),
        )

    @staticmethod
    def _parse_content(
        content_json: str, source: str, total_tokens: int | None = None
    ) -> SentimentAnalysis:
        result = LlmAnalysisPayload.model_validate(json.loads(content_json))
        if result.evidence not in source:
            raise ValueError("LLM evidence is not an exact source fragment")
        return SentimentAnalysis(
            **result.model_dump(), analyzer="llm", total_tokens=total_tokens
        )


async def analyze_with_fallback(
    title: str, content: str, *, force_rules: bool = False
) -> SentimentAnalysis:
    settings = get_settings()
    fallback = RuleBasedSentimentAnalyzer()
    if force_rules or not all((settings.llm_base_url, settings.llm_api_key, settings.llm_model)):
        return fallback.analyze(title, content)

    try:
        return await OpenAICompatibleSentimentAnalyzer(
            settings.llm_base_url, settings.llm_api_key, settings.llm_model
        ).analyze(title, content)
    except (httpx.HTTPError, KeyError, TypeError, ValueError, json.JSONDecodeError) as error:
        return replace(
            fallback.analyze(title, content),
            analyzer="rule_based_fallback",
            fallback_reason=str(error)[:500],
        )
