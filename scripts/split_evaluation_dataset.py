import argparse
import json
import random
from dataclasses import asdict
from pathlib import Path

from app.evaluation import EvaluationExample, load_examples


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="使用固定随机种子将已标注样本切分为开发集和测试集 JSONL。"
    )
    parser.add_argument("--input", type=Path, required=True)
    parser.add_argument(
        "--development-output",
        type=Path,
        default=Path("evaluation/development.jsonl"),
    )
    parser.add_argument("--test-output", type=Path, default=Path("evaluation/test.jsonl"))
    parser.add_argument("--test-ratio", type=float, default=0.2)
    parser.add_argument("--seed", type=int, default=42)
    return parser.parse_args()


def split_examples(
    examples: list[EvaluationExample], test_ratio: float, seed: int
) -> tuple[list[EvaluationExample], list[EvaluationExample]]:
    if len(examples) < 2:
        raise ValueError("need at least two examples to create development and test sets")
    if not 0 < test_ratio < 1:
        raise ValueError("test_ratio must be between 0 and 1")

    shuffled = list(examples)
    random.Random(seed).shuffle(shuffled)
    test_count = min(len(shuffled) - 1, max(1, round(len(shuffled) * test_ratio)))
    return shuffled[test_count:], shuffled[:test_count]


def write_examples(path: Path, examples: list[EvaluationExample]) -> None:
    path.write_text(
        "\n".join(json.dumps(asdict(example), ensure_ascii=False) for example in examples) + "\n",
        encoding="utf-8",
    )


def main() -> None:
    args = parse_args()
    examples = load_examples(args.input)
    development, test = split_examples(examples, args.test_ratio, args.seed)
    write_examples(args.development_output, development)
    write_examples(args.test_output, test)
    print(
        f"已使用种子 {args.seed} 将 {len(examples)} 条样本切分为 "
        f"{len(development)} 条开发集和 {len(test)} 条测试集。"
    )


if __name__ == "__main__":
    main()
