"""
Centralised configuration for the AIS ETL pipeline.
Override any value via environment variables.
"""
import os

DB_CONFIG = {
    "dbname":   os.getenv("AIS_DB_NAME",     "postgres"),
    "user":     os.getenv("AIS_DB_USER",     "postgres"),
    "password": os.getenv("AIS_DB_PASSWORD", "123"),
    "host":     os.getenv("AIS_DB_HOST",     "localhost"),
    "port":     int(os.getenv("AIS_DB_PORT", "5432")),
}

ETL_CONFIG = {
    # How far back to look when running a prediction cycle (seconds)
    "lookback_seconds": int(os.getenv("ETL_LOOKBACK_SECONDS", str(60 * 30))),  # 30 min
    # Maximum gap between AIS messages within one vessel's trajectory
    "max_gap_seconds": int(os.getenv("ETL_MAX_GAP_SECONDS", "600")),
    # Maximum allowed single-step delta for targets (degrees)
    "max_abs_target_delta_degrees": float(os.getenv("ETL_MAX_DELTA_DEG", "0.1")),
    # ETL loop sleep between cycles (seconds)
    "interval_seconds": int(os.getenv("ETL_INTERVAL_SECONDS", "30")),
    # Training: how many days of history to use
    "training_lookback_days": int(os.getenv("ETL_TRAIN_DAYS", "7")),
    # Training schedule: retrain every N hours
    "retrain_interval_hours": int(os.getenv("ETL_RETRAIN_HOURS", "6")),
}
