"""
Centralized configuration for the AIS ETL pipeline.
Override any value via environment variables.
"""
from __future__ import annotations

import os

try:
    from dotenv import load_dotenv
    load_dotenv()
except Exception:
    pass


def _env_bool(name: str, default: bool) -> bool:
    value = os.getenv(name)
    if value is None:
        return default
    return value.strip().lower() in {"1", "true", "yes", "on"}


DB_CONFIG = {
    "dbname": os.getenv("AIS_DB_NAME", "postgres"),
    "user": os.getenv("AIS_DB_USER", "postgres"),
    "password": os.getenv("AIS_DB_PASSWORD", ""),
    "host": os.getenv("AIS_DB_HOST", "localhost"),
    "port": int(os.getenv("AIS_DB_PORT", "5432")),
}

ETL_CONFIG = {
    "lookback_seconds": int(os.getenv("ETL_LOOKBACK_SECONDS", str(60 * 30))),
    "max_gap_seconds": int(os.getenv("ETL_MAX_GAP_SECONDS", "600")),
    "max_abs_target_delta_degrees": float(os.getenv("ETL_MAX_DELTA_DEG", "0.1")),
    "interval_seconds": int(os.getenv("ETL_INTERVAL_SECONDS", "30")),
    "training_lookback_days": int(os.getenv("ETL_TRAIN_DAYS", "7")),
    "retrain_interval_hours": int(os.getenv("ETL_RETRAIN_HOURS", "6")),
    "active_model": os.getenv("ETL_ACTIVE_MODEL", "constant_velocity").strip().lower(),
    "enable_training": _env_bool("ETL_ENABLE_TRAINING", False),
    "ingestor_enabled": _env_bool("ETL_ENABLE_INGESTOR", True),
}
