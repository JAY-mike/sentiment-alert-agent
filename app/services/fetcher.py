import asyncio
import json
import re
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from email.utils import parsedate_to_datetime
from html import unescape
from pathlib import Path
from urllib.parse import parse_qsl, quote_plus, urlencode, urlsplit, urlunsplit
from xml.etree import ElementTree

import httpx

from app.config import get_settings


@dataclass(frozen=True)
class NewsArticle:
    title: str
    source_url: str
    content: str
    published_at: datetime | None = None

 
class FixtureFetcher:
    def __init__(self, fixture_path: Path | None = None) -> None:
        backend_dir = Path(__file__).resolve().parents[2]
        self.fixture_path = fixture_path or backend_dir / "knowledge" / "seed_articles.json"

    async def fetch(self, topic: str, language: str = "auto") -> list[NewsArticle]:
        payload = await asyncio.to_thread(self.fixture_path.read_text, encoding="utf-8")
        articles = json.loads(payload)
        loaded = [
            NewsArticle(
                title=item["title"],
                source_url=item["source_url"],
                content=item["content"],
                published_at=datetime.fromisoformat(item["published_at"]),
            )
            for item in articles
        ]
        # fixture 按场景预先整理，因此主题措辞变化不会改变离线演示结果。
        return normalize_articles(loaded, topic="", max_age=None)


class GoogleNewsRssFetcher:
    base_url = "https://news.google.com/rss/search"

    def __init__(self, max_age_hours: int = 72) -> None:
        self.max_age = timedelta(hours=max_age_hours)

    async def fetch(self, topic: str, language: str = "auto") -> list[NewsArticle]:
        resolved_language = _resolve_language(topic, language)
        locale = "zh-CN&gl=CN&ceid=CN:zh" if resolved_language == "zh" else "en-US&gl=US&ceid=US:en"
        url = f"{self.base_url}?q={quote_plus(topic)}&hl={locale}"
        async with httpx.AsyncClient(timeout=10.0, follow_redirects=True) as client:
            response = await client.get(url)
            response.raise_for_status()
        return normalize_articles(self.parse(response.text), topic, self.max_age)

    @staticmethod
    def parse(xml_content: str) -> list[NewsArticle]:
        root = ElementTree.fromstring(xml_content)
        articles: list[NewsArticle] = []
        for item in root.findall("./channel/item"):
            title = item.findtext("title", default="").strip()
            source_url = item.findtext("link", default="").strip()
            description = unescape(item.findtext("description", default=""))
            published = item.findtext("pubDate")
            published_at = parsedate_to_datetime(published).astimezone(timezone.utc) if published else None
            if title and source_url:
                articles.append(NewsArticle(title, source_url, description, published_at))
        return articles


class GNewsFetcher:
    def __init__(self, api_key: str, base_url: str, max_results: int = 10) -> None:
        if not api_key:
            raise ValueError("GNews API key is not configured")
        self.api_key = api_key
        self.base_url = base_url.rstrip("/")
        self.max_results = max_results

    async def fetch(self, topic: str, language: str = "auto") -> list[NewsArticle]:
        params = {
            "q": topic,
            "lang": _resolve_language(topic, language),
            "max": self.max_results,
            "apikey": self.api_key,
        }
        async with httpx.AsyncClient(timeout=10.0) as client:
            response = await client.get(f"{self.base_url}/search", params=params)
            response.raise_for_status()
        return normalize_articles(
            self.parse(response.json()), topic, timedelta(hours=get_settings().news_max_age_hours)
        )

    @staticmethod
    def parse(payload: dict[str, object]) -> list[NewsArticle]:
        articles: list[NewsArticle] = []
        for item in payload.get("articles", []):
            if not isinstance(item, dict):
                continue
            title = str(item.get("title") or "")
            source_url = str(item.get("url") or "")
            content = str(item.get("content") or item.get("description") or "")
            published = item.get("publishedAt")
            published_at = None
            if isinstance(published, str):
                published_at = datetime.fromisoformat(published.replace("Z", "+00:00"))
            if title and source_url:
                articles.append(NewsArticle(title, source_url, content, published_at))
        return articles


def normalize_articles(
    articles: list[NewsArticle], topic: str, max_age: timedelta | None
) -> list[NewsArticle]:
    """移除过期、重复、格式错误和与主题无关的新闻条目。"""
    topic_terms = set(re.findall(r"[a-z0-9]{3,}|[\u4e00-\u9fff]{2,}", topic.lower()))
    cutoff = datetime.now(timezone.utc) - max_age if max_age else None
    seen_urls: set[str] = set()
    seen_titles: set[str] = set()
    normalized: list[NewsArticle] = []

    for article in articles:
        source_url = _canonical_url(article.source_url)
        title = _clean_text(article.title)
        content = _clean_text(article.content)
        searchable = f"{title} {content}".lower()
        if not source_url or not title:
            continue
        if max_age and article.published_at and article.published_at.astimezone(timezone.utc) < cutoff:
            continue
        if topic_terms and not any(term in searchable for term in topic_terms):
            continue
        title_key = title.casefold()
        if source_url in seen_urls or title_key in seen_titles:
            continue
        seen_urls.add(source_url)
        seen_titles.add(title_key)
        normalized.append(
            NewsArticle(title, source_url, content, article.published_at)
        )
    return normalized


def _canonical_url(value: str) -> str:
    parsed = urlsplit(value.strip())
    if parsed.scheme not in {"http", "https"} or not parsed.netloc:
        return ""
    query = urlencode(
        [
            (key, item)
            for key, item in parse_qsl(parsed.query, keep_blank_values=True)
            if not key.lower().startswith("utm_")
            and key.lower() not in {"gclid", "fbclid"}
        ]
    )
    return urlunsplit((parsed.scheme, parsed.netloc, parsed.path, query, ""))


def _resolve_language(topic: str, requested_language: str) -> str:
    if requested_language in {"en", "zh"}:
        return requested_language
    return "zh" if re.search(r"[\u4e00-\u9fff]", topic) else "en"


def _clean_text(value: str) -> str:
    without_tags = re.sub(r"<[^>]+>", " ", unescape(value))
    return re.sub(r"\s+", " ", without_tags).strip()
