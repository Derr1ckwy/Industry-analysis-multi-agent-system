from __future__ import annotations

import argparse
import os
import shlex
import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
FRONTEND = ROOT / "frontend"
NPM = shutil.which("npm") or "npm"


def run(label: str, command: list[str], *, cwd: Path = ROOT, env=None) -> None:
    print(f"\n==> {label}", flush=True)
    print(f"    {shlex.join(command)}", flush=True)
    subprocess.run(command, cwd=cwd, env=env, check=True)


def main() -> int:
    parser = argparse.ArgumentParser(description="Run the reproducible project acceptance checks.")
    parser.add_argument("--e2e", action="store_true", help="Also run Playwright browser tests.")
    parser.add_argument(
        "--browser-channel",
        help="Optional installed browser channel, for example msedge.",
    )
    args = parser.parse_args()

    commands = [
        ("Ruff", [sys.executable, "-m", "ruff", "check", "backend", "scripts"]),
        (
            "Backend tests and coverage",
            [
                sys.executable,
                "-m",
                "pytest",
                "--cov=app",
                "--cov-report=term",
                "--cov-fail-under=85",
                "-q",
                "--tb=short",
            ],
        ),
        ("Python dependency consistency", [sys.executable, "-m", "pip", "check"]),
        ("Frontend unit tests", [NPM, "test"]),
        ("Frontend production build", [NPM, "run", "build"]),
        ("Frontend formatting", [NPM, "run", "format:check"]),
    ]
    try:
        for label, command in commands:
            run(label, command, cwd=FRONTEND if label.startswith("Frontend") else ROOT)
        if args.e2e:
            env = os.environ.copy()
            env["PATH"] = str(Path(sys.executable).parent) + os.pathsep + env.get("PATH", "")
            if args.browser_channel:
                env["E2E_BROWSER_CHANNEL"] = args.browser_channel
            run("Playwright end-to-end tests", [NPM, "run", "test:e2e"], cwd=FRONTEND, env=env)
    except subprocess.CalledProcessError as exc:
        print(f"\nAcceptance failed: {exc.cmd}", file=sys.stderr)
        return exc.returncode or 1
    except KeyboardInterrupt:
        return 130

    print("\nAll requested acceptance checks passed.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
