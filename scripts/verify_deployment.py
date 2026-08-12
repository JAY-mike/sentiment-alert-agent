import argparse
import json
import sys
from urllib.error import URLError
from urllib.request import urlopen


def fetch_json(url: str) -> dict:
    with urlopen(url, timeout=10) as response:  # noqa: S310 - URL is explicit operator input.
        if response.status != 200:
            raise RuntimeError(f"unexpected HTTP status {response.status} for {url}")
        return json.loads(response.read().decode("utf-8"))


def main() -> int:
    parser = argparse.ArgumentParser(description="验证已部署的 API 是否可用且数据库迁移已完成。")
    parser.add_argument("--base-url", default="http://127.0.0.1:8004")
    args = parser.parse_args()
    base_url = args.base_url.rstrip("/")
    try:
        health = fetch_json(f"{base_url}/health")
        ready = fetch_json(f"{base_url}/ready")
        with urlopen(f"{base_url}/metrics", timeout=10) as response:  # noqa: S310
            metrics = response.read().decode("utf-8")
    except (URLError, RuntimeError, json.JSONDecodeError) as error:
        print(f"deployment verification failed: {error}", file=sys.stderr)
        return 1

    if health.get("status") != "ok" or ready.get("status") != "ready":
        print("deployment verification failed: health or readiness response is invalid", file=sys.stderr)
        return 1
    required_metrics = ("ai_sentiment_database_ready 1", "ai_sentiment_workflow_runs")
    if not all(metric in metrics for metric in required_metrics):
        print("deployment verification failed: required metrics are missing", file=sys.stderr)
        return 1
    print(json.dumps({"health": health, "ready": ready}, ensure_ascii=False))
    print("deployment verification passed")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
