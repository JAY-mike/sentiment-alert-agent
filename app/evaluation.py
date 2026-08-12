import json
from dataclasses import asdict, dataclass
from pathlib import Path


@dataclass(frozen=True)
class EvaluationExample:
    id: str
    title: str
    content: str
    should_alert: bool
    risk_level: str
    evidence: str


@dataclass(frozen=True)
class Prediction:
    id: str
    should_alert: bool
    risk_level: str
    evidence: str
    latency_ms: int
    total_tokens: int = 0
    used_fallback: bool = False


def load_examples(path: Path) -> list[EvaluationExample]:
    examples: list[EvaluationExample] = []
    for line_number, line in enumerate(path.read_text(encoding="utf-8").splitlines(), start=1):
        if not line.strip():
            continue
        try:
            examples.append(EvaluationExample(**json.loads(line)))
        except (TypeError, ValueError, json.JSONDecodeError) as error:
            raise ValueError(f"invalid evaluation row at line {line_number}") from error

    if not examples:
        raise ValueError("evaluation dataset is empty")

    if len({example.id for example in examples}) != len(examples):
        raise ValueError("evaluation example IDs must be unique")

    return examples


def summarize_predictions(
    examples: list[EvaluationExample], predictions: list[Prediction]
) -> dict[str, object]:
    labels = {example.id: example for example in examples}
    if set(labels) != {prediction.id for prediction in predictions}:
        raise ValueError("predictions must contain exactly one result per evaluation example")

    true_positive = false_positive = false_negative = 0
    correct_risk_levels = valid_evidence = predicted_alerts = fallback_count = 0
    expected_alerts = gold_evidence_matches = 0
    total_latency = total_tokens = 0

    for prediction in predictions:
        example = labels[prediction.id]
        total_latency += prediction.latency_ms
        total_tokens += prediction.total_tokens
        fallback_count += prediction.used_fallback

        if prediction.should_alert:
            predicted_alerts += 1
            source = f"{example.title}\n{example.content}"
            valid_evidence += bool(prediction.evidence) and prediction.evidence in source

        if example.should_alert:
            expected_alerts += 1
            gold_evidence_matches += prediction.should_alert and prediction.evidence == example.evidence

        if prediction.should_alert and example.should_alert:
            true_positive += 1

        elif prediction.should_alert and not example.should_alert:
            false_positive += 1

        elif not prediction.should_alert and example.should_alert:
            false_negative += 1

        correct_risk_levels += prediction.risk_level == example.risk_level

    precision = true_positive / (true_positive + false_positive) if true_positive + false_positive else 0.0
    recall = true_positive / (true_positive + false_negative) if true_positive + false_negative else 0.0
    f1 = 2 * precision * recall / (precision + recall) if precision + recall else 0.0
    return {
        "count": len(examples),
        "precision": round(precision, 4),
        "recall": round(recall, 4),
        "f1": round(f1, 4),
        "risk_level_accuracy": round(correct_risk_levels / len(examples), 4),
        "evidence_source_exact_rate": round(valid_evidence / predicted_alerts, 4)
        if predicted_alerts
        else 0.0,
        "evidence_gold_match_rate": round(gold_evidence_matches / expected_alerts, 4)
        if expected_alerts
        else 0.0,
        "llm_fallback_count": fallback_count,
        "average_latency_ms": round(total_latency / len(examples), 2),
        "total_tokens": total_tokens,
        "predictions": [asdict(prediction) for prediction in predictions],
    }
