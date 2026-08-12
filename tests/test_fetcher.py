import pytest

from datetime import datetime, timedelta, timezone

from app.services.fetcher import (
    FixtureFetcher,
    GNewsFetcher,
    GoogleNewsRssFetcher,
    NewsArticle,
    _resolve_language,
    normalize_articles,
)


@pytest.mark.anyio
async def test_fixture_fetcher_loads_repeatable_articles() -> None:
    articles = await FixtureFetcher().fetch("Tesla reputation risk")

    assert len(articles) == 20
    assert articles[0].source_url.startswith("https://")


def test_rss_parser_extracts_an_article() -> None:
    xml = """<rss><channel><item><title>Risk headline</title><link>https://example.com/a</link><description>Investigation announced.</description><pubDate>Fri, 01 Aug 2026 08:00:00 GMT</pubDate></item></channel></rss>"""

    articles = GoogleNewsRssFetcher.parse(xml)

    assert articles[0].title == "Risk headline"
    assert articles[0].published_at is not None


def test_gnews_parser_extracts_an_article() -> None:
    payload = {
        "articles": [
            {
                "title": "Tesla investigation update",
                "url": "https://example.com/gnews",
                "description": "Regulators opened an investigation.",
                "content": "Regulators opened an investigation after a safety review.",
                "publishedAt": "2026-08-06T08:00:00Z",
            }
        ]
    }

    articles = GNewsFetcher.parse(payload)

    assert articles[0].source_url == "https://example.com/gnews"
    assert articles[0].content == "Regulators opened an investigation after a safety review."
    assert articles[0].published_at is not None


def test_gnews_parser_falls_back_to_description_when_content_is_missing() -> None:
    payload = {
        "articles": [
            {
                "title": "Tesla update",
                "url": "https://example.com/gnews-fallback",
                "description": "Description remains available.",
            }
        ]
    }

    articles = GNewsFetcher.parse(payload)

    assert articles[0].content == "Description remains available."


def test_normalizer_filters_old_unrelated_and_duplicate_articles() -> None:
    now = datetime.now(timezone.utc)
    articles = [
        NewsArticle(
            "Tesla recall",
            "https://example.com/a?utm_source=news&id=7#fragment",
            "Tesla issued a recall",
            now,
        ),
        NewsArticle("Tesla recall", "https://example.com/b", "Duplicate title", now),
        NewsArticle("Other company update", "https://example.com/c", "No matching topic", now),
        NewsArticle("Tesla old news", "https://example.com/d", "Old news", now - timedelta(days=10)),
    ]

    normalized = normalize_articles(articles, "Tesla reputation risk", timedelta(hours=72))

    assert len(normalized) == 1
    assert normalized[0].source_url == "https://example.com/a?id=7"


def test_normalizer_keeps_a_matching_chinese_topic() -> None:
    article = NewsArticle(
        "特斯拉宣布召回部分车辆",
        "https://example.com/zh",
        "监管部门要求企业说明安全风险。",
        datetime.now(timezone.utc),
    )

    normalized = normalize_articles([article], "特斯拉 召回", timedelta(hours=72))

    assert [item.title for item in normalized] == ["特斯拉宣布召回部分车辆"]
    assert _resolve_language("特斯拉 召回", "auto") == "zh"
    assert _resolve_language("Tesla recall", "auto") == "en"
