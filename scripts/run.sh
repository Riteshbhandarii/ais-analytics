#!/usr/bin/env bash
set -euo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$ROOT_DIR"

if [[ -d ".venv" ]]; then
  # shellcheck disable=SC1091
  source ".venv/bin/activate"
else
  echo "No .venv found. Using the current Python environment."
fi

echo "== AIS Analytics startup =="

echo "== Preflight =="
if [[ ! -f ".env" ]]; then
  echo "No .env file found."
  echo "Create one with: cp .env.example .env"
  echo "Then set AIS_DB_PASSWORD to match your local PostgreSQL user."
  echo
fi

echo "Checking Python dependencies..."
python3 - <<'PY'
import importlib.util
import sys

required_modules = [
    "pytest",
    "pandas",
    "numpy",
    "psycopg2",
    "fastapi",
    "uvicorn",
    "paho.mqtt",
    "certifi",
    "dotenv",
]

missing = [name for name in required_modules if importlib.util.find_spec(name) is None]
if missing:
    print("Missing Python packages: " + ", ".join(missing))
    print("Install dependencies with:")
    print("  python3 -m pip install -r requirements.txt")
    sys.exit(1)
PY
echo "Dependency check passed."
echo

echo "-- Test phase --"
echo "Testing ETL pipeline behavior:"
echo "  - cleaning invalid AIS records"
echo "  - building movement features"
echo "  - predicting next position with constant velocity"
echo "  - loading latest predictions per AIS message"
echo "  - returning a run_once summary and closing the DB connection"
echo
echo "+ python3 -m pytest -v"
python3 -m pytest -v

echo
echo "--App phase --"
echo "Tests passed. Starting AIS Analytics and opening the dashboard..."
echo "Requires PostgreSQL to be running and reachable through AIS_DB_* settings."
echo "+ ETL_RUN_TESTS_ON_STARTUP=0 python3 -m ais_etl"
ETL_RUN_TESTS_ON_STARTUP=0 python3 -m ais_etl
