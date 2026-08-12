import argparse
import csv
import json
from pathlib import Path


VALID_RISK_LEVELS = {"low", "medium", "high"}


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="校验人工标签并生成评估 JSONL。")
    parser.add_argument("--input", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--minimum-count", type=int, default=120)
    return parser.parse_args()


def parse_boolean(value: str, row_number: int) -> bool:
    normalized = value.strip().lower()
    if normalized == "true":
        return True
    if normalized == "false":
        return False
    raise ValueError(f"row {row_number}: should_alert must be true or false")


def main() -> None:
    args = parse_args()
    with args.input.open(encoding="utf-8-sig", newline="") as input_file:
        rows = list(csv.DictReader(input_file))
    if len(rows) < args.minimum_count:
        raise ValueError(f"need at least {args.minimum_count} rows, found {len(rows)}")

    examples: list[dict[str, object]] = []
    seen_ids: set[str] = set()
    for row_number, row in enumerate(rows, start=2):
        identifier = row["id"].strip()
        title = row["title"].strip()
        content = row["content"].strip()
        should_alert = parse_boolean(row["should_alert"], row_number)
        risk_level = row["risk_level"].strip().lower()
        evidence = row["evidence"].strip()
        if not identifier or identifier in seen_ids:
            raise ValueError(f"row {row_number}: id must be present and unique")
        if risk_level not in VALID_RISK_LEVELS:
            raise ValueError(f"row {row_number}: invalid risk_level")
        if should_alert != (risk_level in {"medium", "high"}):
            raise ValueError(f"row {row_number}: should_alert and risk_level disagree")
        if evidence not in f"{title}\n{content}":
            raise ValueError(f"row {row_number}: evidence must be an exact source fragment")
        seen_ids.add(identifier)
        examples.append(
            {
                "id": identifier,
                "title": title,
                "content": content,
                "should_alert": should_alert,
                "risk_level": risk_level,
                "evidence": evidence,
            }
        )
    args.output.write_text(
        "\n".join(json.dumps(example, ensure_ascii=False) for example in examples) + "\n",
        encoding="utf-8",
    )
    print(f"Validated {len(examples)} examples into {args.output}")


if __name__ == "__main__":
    main()
