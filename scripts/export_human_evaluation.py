import argparse
import json
from pathlib import Path

from app.services.human_evaluation import export_evaluation_workbook


def main() -> None:
    parser = argparse.ArgumentParser(description="Export reports and a manual evaluation workbook.")
    parser.add_argument("--runs", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    runs = [json.loads(line) for line in args.runs.read_text(encoding="utf-8").splitlines() if line]
    path = export_evaluation_workbook(runs, args.output.resolve())
    print(f"Workbook: {path}")
    print(f"Reports to evaluate: {len(runs)}")


if __name__ == "__main__":
    main()
