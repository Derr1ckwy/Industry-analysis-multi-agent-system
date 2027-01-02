import argparse
import csv
import json
from pathlib import Path

import requests

FIELDS = ["month", "object", "caliber", "sales", "unit", "source_url", "published_at"]


def main() -> None:
    parser = argparse.ArgumentParser(description="Export a real task as an experiment snapshot.")
    parser.add_argument("--task-id", required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--api-url", default="http://127.0.0.1:8000/api")
    parser.add_argument("--name", default="real-model-comparison")
    parser.add_argument(
        "--mode", choices=["offline", "openai_compatible"], default="openai_compatible"
    )
    parser.add_argument(
        "--months", help="Comma-separated report months; defaults to the task month."
    )
    parser.add_argument("--repetitions", type=int, default=1)
    args = parser.parse_args()
    output = args.output.resolve()
    output.mkdir(parents=True, exist_ok=False)

    session = requests.Session()
    session.trust_env = False

    def get(path: str):
        response = session.get(f"{args.api_url.rstrip('/')}{path}", timeout=90)
        response.raise_for_status()
        return response.json()

    task = get(f"/tasks/{args.task_id}")
    dataset = get(f"/tasks/{args.task_id}/sales-data")
    records = dataset["records"]
    if not records:
        raise ValueError("The source task has no sales records")
    with (output / "sales_snapshot.csv").open("x", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=FIELDS, lineterminator="\n")
        writer.writeheader()
        for record in records:
            writer.writerow(
                {
                    "month": record["month"],
                    "object": record["statistical_object"],
                    "caliber": record["statistical_caliber"],
                    "sales": record["sales_volume"],
                    "unit": "辆",
                    "source_url": record["source_url"],
                    "published_at": record["published_at"],
                }
            )

    topics = (dataset.get("collection") or {}).get("topic_metrics", [])
    (output / "topic_metrics.json").write_text(
        json.dumps(topics, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    evidence = []
    for source in get(f"/tasks/{args.task_id}/sources"):
        for chunk in get(f"/tasks/{args.task_id}/sources/{source['id']}/chunks"):
            evidence.append(
                {
                    "source_id": source["id"],
                    "chunk_id": chunk["id"],
                    "source_title": source["title"],
                    "quote": chunk["content"],
                    "url": source.get("url"),
                    "page_no": chunk.get("page_no"),
                    "ordinal": chunk["ordinal"],
                    "published_at": source.get("published_at"),
                }
            )
    (output / "evidence_snapshot.json").write_text(
        json.dumps(evidence, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    months = args.months.split(",") if args.months else [task["report_month"]]
    config = {
        "name": args.name,
        "mode": args.mode,
        "report_months": months,
        "repetitions": args.repetitions,
        "statistical_object": task["statistical_object"],
        "statistical_caliber": task["statistical_caliber"],
        "sales_csv_path": "sales_snapshot.csv",
        "evidence_path": "evidence_snapshot.json",
        "topic_metrics_path": "topic_metrics.json",
        "max_revisions": 0,
        "model_review": True,
        "source_task_id": args.task_id,
    }
    (output / "config.json").write_text(
        json.dumps(config, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    print(f"Snapshot: {output}")
    print(f"Records: {len(records)}; topics: {len(topics)}; evidence: {len(evidence)}")


if __name__ == "__main__":
    main()
