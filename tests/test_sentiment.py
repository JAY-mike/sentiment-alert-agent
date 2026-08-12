import pytest

from app.services.sentiment import (
    OpenAICompatibleSentimentAnalyzer,
    RuleBasedSentimentAnalyzer,
    analyze_with_fallback,
)


def test_high_risk_terms_create_an_alert() -> None:
    title = "Regulator opens investigation"
    content = "The company announced a recall after a safety crash."
    result = RuleBasedSentimentAnalyzer().analyze(title, content)

    assert result.risk_level == "high"
    assert result.should_alert is True
    assert "investigation" in result.evidence.lower()
    assert result.evidence in f"{title}\n{content}"


def test_neutral_article_does_not_create_an_alert() -> None:
    result = RuleBasedSentimentAnalyzer().analyze(
        "New charging site opens", "The station expands access for local drivers."
    )

    assert result.risk_level == "low"
    assert result.should_alert is False


def test_chinese_investigation_is_high_risk_with_source_evidence() -> None:
    title = "监管部门对特斯拉展开调查"
    content = "公司表示将配合调查。"

    result = RuleBasedSentimentAnalyzer().analyze(title, content)

    assert result.risk_level == "high"
    assert result.should_alert is True
    assert result.evidence == title


@pytest.mark.anyio
async def test_missing_llm_settings_uses_deterministic_fallback(monkeypatch: pytest.MonkeyPatch) -> None:
    from app.config import get_settings

    monkeypatch.setenv("LLM_BASE_URL", "")
    monkeypatch.setenv("LLM_API_KEY", "")
    monkeypatch.setenv("LLM_MODEL", "")
    get_settings.cache_clear()
    result = await analyze_with_fallback("Complaint reported", "Customers filed a complaint.")

    assert result.analyzer == "rule_based"
    get_settings.cache_clear()


@pytest.mark.anyio
async def test_rules_mode_skips_configured_llm() -> None:
    result = await analyze_with_fallback(
        "Regulator opens investigation",
        "The company announced a recall after a safety crash.",
        force_rules=True,
    )

    assert result.analyzer == "rule_based"
    assert result.should_alert is True


def test_llm_output_requires_an_exact_source_citation() -> None:
    source = "TITLE: Tesla issues recall\nCONTENT: The recall affects a limited vehicle batch."
    content = (
        '{"sentiment":"negative","risk_level":"high","should_alert":true,'
        '"summary":"Recall requires review.",'
        '"evidence":"The recall affects a limited vehicle batch."}'
    )

    result = OpenAICompatibleSentimentAnalyzer._parse_content(content, source)

    assert result.analyzer == "llm"
    assert result.evidence in source
