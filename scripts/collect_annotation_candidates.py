import argparse
import asyncio
import json
from dataclasses import asdict
from pathlib import Path

from app.config import get_settings
from app.services.fetcher import GNewsFetcher


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="收集供人工标注的 GNews 新闻候选。")
    parser.add_argument("--topic", required=True, help="写入每条候选记录的监控主题。")
    parser.add_argument("--query", action="append", required=True, help="GNews 查询词，可重复传入。")
    parser.add_argument("--output", type=Path, default=Path("evaluation/candidates.jsonl"))
    return parser.parse_args()


async def main() -> None:
    args = parse_args()
    settings = get_settings()
    fetcher = GNewsFetcher(
        settings.gnews_api_key or "",
        settings.gnews_api_base_url,
        settings.gnews_max_results,
    )
    rows: list[dict[str, object]] = []
    seen_urls: set[str] = set()
    for query in args.query:
        for article in await fetcher.fetch(query):
            if article.source_url in seen_urls:
                continue
            seen_urls.add(article.source_url)
            row = asdict(article)
            row["topic"] = args.topic
            row["source_query"] = query
            row["annotation_status"] = "unlabeled"
            rows.append(row)
    args.output.write_text(
        "\n".join(json.dumps(row, ensure_ascii=False, default=str) for row in rows) + "\n",
        encoding="utf-8",
    )
    print(f"已收集 {len(rows)} 篇不重复新闻，写入 {args.output}")


if __name__ == "__main__":
    asyncio.run(main())
