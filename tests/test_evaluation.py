from pathlib import Path

from app.evaluation import EvaluationExample, Prediction, load_examples, summarize_predictions
from scripts.split_evaluation_dataset import split_examples


def test_evaluation_summary_reports_alert_and_evidence_metrics() -> None:
    examples = [
        EvaluationExample("a", "Alert", "Exact evidence", True, "high", "evidence"),
        EvaluationExample("b", "Normal", "No incident", False, "low", "Normal"),
    ]
    predictions = [
        Prediction("a", True, "high", "evidence", latency_ms=10, total_tokens=20),
        Prediction("b", True, "medium", "not from source", latency_ms=30, total_tokens=30),
    ]

    report = summarize_predictions(examples, predictions)

    assert report["precision"] == 0.5
    assert report["recall"] == 1.0
    assert report["evidence_source_exact_rate"] == 0.5
    assert report["evidence_gold_match_rate"] == 1.0
    assert report["llm_fallback_count"] == 0
    assert report["total_tokens"] == 50


def test_dataset_split_is_reproducible_and_has_no_overlap() -> None:
    examples = [
        EvaluationExample(str(index), "title", "content", False, "low", "title")
        for index in range(10)
    ]

    development, test = split_examples(examples, test_ratio=0.2, seed=7)
    repeated_development, repeated_test = split_examples(examples, test_ratio=0.2, seed=7)

    assert len(development) == 8
    assert len(test) == 2
    assert {example.id for example in development}.isdisjoint(
        {example.id for example in test}
    )
    assert [example.id for example in development] == [
        example.id for example in repeated_development
    ]
    assert [example.id for example in test] == [example.id for example in repeated_test]


def test_zh_en_benchmark_has_balanced_fixed_examples() -> None:
    dataset = Path("evaluation/benchmark_zh_en_v1.jsonl")
    examples = load_examples(dataset)

    assert len(examples) == 40
    assert len([item for item in examples if item.id.startswith("zh-")]) == 20
    assert len([item for item in examples if item.id.startswith("en-")]) == 20
    assert {item.risk_level for item in examples} == {"low", "medium", "high"}
