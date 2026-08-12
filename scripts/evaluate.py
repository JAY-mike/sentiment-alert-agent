import argparse
import asyncio
import json
from pathlib import Path
from time import perf_counter

from sqlalchemy import select
from sqlalchemy.ext.asyncio import async_sessionmaker

from app.agent.engine import ControlledReActEngine
from app.config import get_settings
from app.database import create_database_engine
from app.evaluation import EvaluationExample, Prediction, load_examples, summarize_predictions
from app.models import Alert, Base, Result, Task
from app.services.sentiment import analyze_with_fallback, OpenAICompatibleSentimentAnalyzer, RuleBasedSentimentAnalyzer


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="在已标注 JSONL 数据上评估告警策略。")
    parser.add_argument("--dataset", type=Path, default=Path("evaluation/smoke.jsonl"))
    parser.add_argument("--strategy", choices=("rules", "llm", "agent"), default="rules")
    parser.add_argument("--cost-per-million-tokens", type=float, default=0.0)
    parser.add_argument("--output", type=Path)
    return parser.parse_args()


def evaluate_rules(examples: list[EvaluationExample]) -> list[Prediction]:
    analyzer = RuleBasedSentimentAnalyzer()
    predictions: list[Prediction] = []
    for example in examples:
        started_at = perf_counter()
        result = analyzer.analyze(example.title, example.content)
        predictions.append(
            Prediction(
                id=example.id,
                should_alert=result.should_alert,
                risk_level=result.risk_level,
                evidence=result.evidence,
                latency_ms=int((perf_counter() - started_at) * 1000),
            )
        )
    return predictions


def get_llm_analyzer() -> OpenAICompatibleSentimentAnalyzer:
    settings = get_settings()
    if not all((settings.llm_base_url, settings.llm_api_key, settings.llm_model)):
        raise RuntimeError("LLM strategy requires LLM_BASE_URL, LLM_API_KEY, and LLM_MODEL")
    return OpenAICompatibleSentimentAnalyzer(
        settings.llm_base_url, settings.llm_api_key, settings.llm_model
    )


async def evaluate_llm(examples: list[EvaluationExample]) -> list[Prediction]:
    get_llm_analyzer()
    predictions: list[Prediction] = []
    for example in examples:
        started_at = perf_counter()
        result = await analyze_with_fallback(example.title, example.content)
        predictions.append(
            Prediction(
                id=example.id,
                should_alert=result.should_alert,
                risk_level=result.risk_level,
                evidence=result.evidence,
                latency_ms=int((perf_counter() - started_at) * 1000),
                total_tokens=result.total_tokens or 0,
                used_fallback=result.analyzer == "rule_based_fallback",
            )
        )
    return predictions


async def evaluate_agent(examples: list[EvaluationExample]) -> list[Prediction]:
    analyzer = get_llm_analyzer()
    engine = create_database_engine("sqlite+aiosqlite:///:memory:")
    async with engine.begin() as connection:
        await connection.run_sync(Base.metadata.create_all)
    session_factory = async_sessionmaker(engine, expire_on_commit=False)
    predictions: list[Prediction] = []

    try:
        for example in examples:
            async with session_factory() as session:
                # Agent 使用与单次 LLM 基线相同的结构化文章分析结果。
                pre_analysis = await analyzer.analyze(example.title, example.content)
                task = Task(topic=f"evaluation-{example.id}")
                session.add(task)
                await session.flush()
                result = Result(
                    task_id=task.id,
                    source_url=f"https://evaluation.local/{example.id}",
                    title=example.title,
                    content=example.content,
                    analysis={
                        "risk_level": pre_analysis.risk_level,
                        "sentiment": pre_analysis.sentiment,
                    },
                )
                session.add(result)
                await session.commit()

                started_at = perf_counter()
                run = await ControlledReActEngine.from_settings().run(session, task)
                alert = await session.scalar(select(Alert).where(Alert.result_id == result.id))
                predictions.append(
                    Prediction(
                        id=example.id,
                        should_alert=alert is not None,
                        risk_level=alert.risk_level if alert else "low",
                        evidence=alert.evidence if alert else "",
                        latency_ms=int((perf_counter() - started_at) * 1000),
                        total_tokens=(pre_analysis.total_tokens or 0) + run.total_tokens,
                    )
                )
    finally:
        await engine.dispose()
    return predictions


async def main() -> None:
    args = parse_args()
    examples = load_examples(args.dataset)
    if args.strategy == "rules":
        predictions = evaluate_rules(examples)
    elif args.strategy == "llm":
        predictions = await evaluate_llm(examples)
    else:
        predictions = await evaluate_agent(examples)

    report = summarize_predictions(examples, predictions)
    report["strategy"] = args.strategy
    report["dataset"] = str(args.dataset)
    report["estimated_cost"] = round(
        report["total_tokens"] / 1_000_000 * args.cost_per_million_tokens, 6
    )
    rendered = json.dumps(report, ensure_ascii=False, indent=2)
    print(rendered)
    if args.output:
        args.output.write_text(rendered, encoding="utf-8")


if __name__ == "__main__":
    asyncio.run(main())
