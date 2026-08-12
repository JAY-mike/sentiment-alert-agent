from app.services.judge import LlmJudge


def test_judge_parses_structured_verdict_and_keeps_deterministic_evidence_check() -> None:
    judge = LlmJudge("https://example.com/v1", "test-key", "judge-model")
    verdict = judge._parse(
        '{"verdict":"needs_review","decision_score":3,"evidence_score":2,'
        '"reasoning":"Evidence is incomplete."}',
        evidence_is_exact=False,
    )

    assert verdict.verdict == "needs_review"
    assert verdict.evidence_is_exact is False
    assert verdict.judge_model == "judge-model"
