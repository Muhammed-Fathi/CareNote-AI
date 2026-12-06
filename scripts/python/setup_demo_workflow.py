#!/usr/bin/env python3
"""Prepare synthetic Cases A, B and C through real upload/extraction/verify services.

Usage (after `python -m app.services.seed`):
    PYTHONPATH=backend DEMO_MODE=true DEMO_WORKFLOW_ENABLED=true \
      python scripts/python/setup_demo_workflow.py --password "$DEMO_SEED_PASSWORD"

Never hardcodes credentials; reads `--password` or `DEMO_SEED_PASSWORD`.
ACADEMIC / SYNTHETIC DATA ONLY — NOT FOR CLINICAL USE.
"""

from __future__ import annotations

import argparse
import getpass
import json
import os
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]
if str(REPO_ROOT / "backend") not in sys.path:
    sys.path.insert(0, str(REPO_ROOT / "backend"))

from app.core.config import get_settings  # noqa: E402
from app.db.session import get_engine  # noqa: E402
from app.services.demo_setup import prepare_demo_cases, results_as_dicts  # noqa: E402


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0] if __doc__ else None)
    parser.add_argument(
        "--password",
        default=None,
        help="Local seed password (defaults to DEMO_SEED_PASSWORD, then interactive prompt)",
    )
    parser.add_argument(
        "--cases",
        default="A,B,C",
        help="Comma-separated subset of A,B,C (default: A,B,C)",
    )
    args = parser.parse_args(argv)
    password = args.password or os.environ.get("DEMO_SEED_PASSWORD")
    if not password:
        password = getpass.getpass("Local DEMO_SEED_PASSWORD: ")
    cases = tuple(part.strip().upper() for part in args.cases.split(",") if part.strip())
    if not cases or any(case not in {"A", "B", "C"} for case in cases):
        parser.error("--cases must be a comma-separated subset of A,B,C")

    settings = get_settings()
    if not settings.demo_workflow_active:
        print(
            "Refusing: set DEMO_MODE=true, DEMO_WORKFLOW_ENABLED=true and APP_ENV=local "
            "(or APP_ENV=test in tests) before running demo setup.",
            file=sys.stderr,
        )
        return 2
    results = prepare_demo_cases(settings, app_engine=get_engine(), password=password, cases=cases)
    print(
        json.dumps(
            {
                "demo_only": True,
                "disclaimer": "EDUCATIONAL / SYNTHETIC DATA / NOT FOR CLINICAL USE",
                "cases": results_as_dicts(results),
            },
            indent=2,
        )
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
