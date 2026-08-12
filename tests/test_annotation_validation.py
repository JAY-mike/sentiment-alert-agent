import csv
import subprocess
from pathlib import Path

import pytest


def write_sheet(path: Path, rows: list[dict[str, str]]) -> None:
    with path.open("w", encoding="utf-8-sig", newline="") as output:
        writer = csv.DictWriter(output, fieldnames=rows[0].keys())
        writer.writeheader()
        writer.writerows(rows)


def test_annotation_validator_rejects_non_source_evidence(tmp_path: Path) -> None:
    sheet = tmp_path / "sheet.csv"
    output = tmp_path / "output.jsonl"
    write_sheet(
        sheet,
        [
            {
                "id": "sample-1",
                "title": "Recall announced",
                "content": "The company announced a recall.",
                "should_alert": "true",
                "risk_level": "high",
                "evidence": "invented evidence",
            }
        ],
    )

    result = subprocess.run(
        [
            ".venv\\Scripts\\python.exe",
            "-m",
            "scripts.validate_annotations",
            "--input",
            str(sheet),
            "--output",
            str(output),
            "--minimum-count",
            "1",
        ],
        capture_output=True,
        text=True,
        check=False,
    )

    assert result.returncode != 0
    assert "evidence must be an exact source fragment" in result.stderr
