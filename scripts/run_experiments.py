import argparse
import json
import sys
from datetime import UTC, datetime
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PROJECT_ROOT / "backend"))

from app.core.config import Settings  # noqa: E402
from app.services.experiments import ExperimentRunner, experiment_slug  # noqa: E402
from app.services.model_client import create_model_client  # noqa: E402


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Run single-agent and LangGraph comparison experiments"
    )
    parser.add_argument("--config", type=Path, required=True)
    parser.add_argument("--output", type=Path, default=PROJECT_ROOT / "outputs" / "experiments")
    parser.add_argument("--run-id")
    args = parser.parse_args()
    config_path = args.config.resolve()
    config = json.loads(config_path.read_text(encoding="utf-8"))
    mode = config.get("mode", "offline")
    settings = Settings(model_provider=mode)
    model_client = create_model_client(settings) if mode == "openai_compatible" else None
    run_id = args.run_id or (
        f"{experiment_slug(config['name'])}-{datetime.now(UTC).strftime('%Y%m%dT%H%M%SZ')}"
    )
    output_dir = args.output.resolve() / run_id
    runner = ExperimentRunner(settings, model_client)
    summary = runner.run(config, output_dir, config_path.parent)
    variants = summary["variants"]
    print(f"Experiment results: {output_dir}")
    for variant, values in variants.items():
        print(
            f"{variant}: {values['success_count']}/{values['run_count']} succeeded, "
            f"model calls={values['model_calls']}"
        )


if __name__ == "__main__":
    main()
