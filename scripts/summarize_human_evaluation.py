import argparse
import json
from pathlib import Path

from app.services.human_evaluation import attach_manual_evaluation, summarize_evaluation_workbook


def main() -> None:
    parser = argparse.ArgumentParser(description="Summarize completed manual evaluations.")
    parser.add_argument("--workbook", type=Path, required=True)
    parser.add_argument("--output", type=Path)
    parser.add_argument("--summary", type=Path, help="Optional summary.json to update in place.")
    args = parser.parse_args()
    manual = summarize_evaluation_workbook(args.workbook)
    output = args.output or args.workbook.parent / "manual_evaluation.json"
    output.write_text(json.dumps(manual, ensure_ascii=False, indent=2), encoding="utf-8")
    if args.summary:
        summary = json.loads(args.summary.read_text(encoding="utf-8"))
        updated = attach_manual_evaluation(summary, manual)
        args.summary.write_text(json.dumps(updated, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"Manual evaluation: {output}")
    print(f"Evaluated reports: {manual['evaluated_run_count']}/{manual['run_count']}")


if __name__ == "__main__":
    main()
