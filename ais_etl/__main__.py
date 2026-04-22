from __future__ import annotations

import os
import subprocess
import sys

from .main import main


def _env_enabled(name: str, default: bool) -> bool:
    value = os.getenv(name)
    if value is None:
        return default
    return value.strip().lower() in {"1", "true", "yes", "on"}


def _run_startup_tests() -> None:
    if not _env_enabled("ETL_RUN_TESTS_ON_STARTUP", True):
        return

    result = subprocess.run([sys.executable, "-m", "pytest"], check=False)
    if result.returncode != 0:
        raise SystemExit(result.returncode)


_run_startup_tests()
main()
