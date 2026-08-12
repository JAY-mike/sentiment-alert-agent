import argparse
import csv
import hashlib
import json
from pathlib import Path


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="将收集到的候选转换为人工标注 CSV。")
    parser.add_argument("--input", type=Path, required=True)
    parser.add_argument("--output", type=Path, default=Path("evaluation/annotation_sheet.csv"))
    return parser.parse_args()


def main() -> None:
    args = parse_args()
    rows = [json.loads(line) for line in args.input.read_text(encoding="utf-8").splitlines() if line]
    fieldnames = [
        "id",
        "topic",
        "source_query",
        "title",
        "source_url",
        "published_at",
        "content",
        "should_alert",
        "risk_level",
        "evidence",
        "notes",
    ]
    with args.output.open("w", encoding="utf-8-sig", newline="") as output:
        writer = csv.DictWriter(output, fieldnames=fieldnames)
        writer.writeheader()
        for row in rows:
            source_url = str(row["source_url"])
            writer.writerow(
                {
                    "id": hashlib.sha256(source_url.encode()).hexdigest()[:12],
                    "topic": row.get("topic", ""),
                    "source_query": row.get("source_query", ""),
                    "title": row["title"],
                    "source_url": source_url,
                    "published_at": row.get("published_at", ""),
                    "content": row["content"],
                    "should_alert": "",
                    "risk_level": "",
                    "evidence": "",
                    "notes": "",
                }
            )
    print(f"已准备 {len(rows)} 条标注记录，写入 {args.output}")


if __name__ == "__main__":
    main()
