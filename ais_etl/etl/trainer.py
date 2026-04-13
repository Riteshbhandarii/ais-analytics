"""
Trainer — pulls historical data, trains XGBoost residual model, saves artifact.
Can be run as a script or called from an APScheduler job.
"""
from __future__ import annotations

import gc
import logging
import pickle
import threading
from datetime import datetime, timezone
from pathlib import Path

import numpy as np
import pandas as pd
import psycopg2

from .config import DB_CONFIG, ETL_CONFIG
from .model import MODEL_FILE_LOCK, XGB_MODEL_PATH
from .pipeline import extract, clean, build_features

logger = logging.getLogger(__name__)

MODELS_DIR = Path(__file__).parent.parent / "models"
MODELS_DIR.mkdir(exist_ok=True)
TRAINING_LOCK = threading.Lock()

NUMERIC_FEATURES = [
    "latitude", "longitude", "sog", "cog",
    "delta_time_sec", "delta_latitude", "delta_longitude",
    "delta_sog", "delta_latitude_lag2", "delta_longitude_lag2",
    "course_change_deg", "acceleration_sog",
    "time_distance_proxy", "rolling_std_sog_3", "rolling_std_cog_3",
]

XGB_PARAMS = {
    "objective":       "reg:squarederror",
    "eval_metric":     "rmse",
    "eta":             0.03,
    "max_depth":       5,
    "min_child_weight": 6,
    "subsample":       0.9,
    "colsample_bytree": 0.9,
    "lambda":          3.0,
    "alpha":           0.5,
    "tree_method":     "hist",
    "seed":            42,
}

MAX_GAP   = ETL_CONFIG["max_gap_seconds"]
MAX_DELTA = ETL_CONFIG["max_abs_target_delta_degrees"]


def _make_targets(df: pd.DataFrame) -> pd.DataFrame:
    """Add next-step targets (mirroring the notebook)."""
    grp = df.groupby("mmsi", sort=False)
    df = df.copy()
    df["next_ais_time"]  = grp["ais_time"].shift(-1)
    df["next_latitude"]  = grp["latitude"].shift(-1)
    df["next_longitude"] = grp["longitude"].shift(-1)
    df["target_delta_latitude"]  = df["next_latitude"]  - df["latitude"]
    df["target_delta_longitude"] = df["next_longitude"] - df["longitude"]
    df["target_time_gap_sec"] = (df["next_ais_time"] - df["ais_time"]).dt.total_seconds()

    df = df.dropna(subset=["next_latitude", "next_longitude"])
    df = df[
        df["target_time_gap_sec"].le(MAX_GAP)
        & df["target_delta_latitude"].abs().le(MAX_DELTA)
        & df["target_delta_longitude"].abs().le(MAX_DELTA)
    ].reset_index(drop=True)
    return df


def _encode(df: pd.DataFrame, medians: pd.Series, feature_cols: list[str]):
    import xgboost as xgb
    numeric = df[feature_cols].fillna(medians).astype("float32")
    return xgb.DMatrix(numeric, feature_names=feature_cols)


def train(lookback_days: int = ETL_CONFIG["training_lookback_days"]) -> None:
    """Pull data for `lookback_days`, train XGBoost, save artifact."""
    logger.info("Training started (lookback=%d days)", lookback_days)

    conn = psycopg2.connect(**DB_CONFIG)
    try:
        df = extract(conn, lookback_seconds=lookback_days * 86_400)
    finally:
        conn.close()

    df = clean(df)
    df = build_features(df)
    df = _make_targets(df)

    if len(df) < 1_000:
        logger.warning("Too few rows (%d) to train — skipping.", len(df))
        return

    df = df.sort_values("ais_time").reset_index(drop=True)
    n = len(df)
    train_end = int(n * 0.70)
    valid_end = int(n * 0.85)
    train_df = df.iloc[:train_end]
    valid_df = df.iloc[train_end:valid_end]

    feature_cols = [c for c in NUMERIC_FEATURES if c in df.columns]
    medians = train_df[feature_cols].median()

    vel_lat_train = train_df["delta_latitude"].fillna(0).to_numpy(dtype=np.float32)
    vel_lon_train = train_df["delta_longitude"].fillna(0).to_numpy(dtype=np.float32)
    vel_lat_valid = valid_df["delta_latitude"].fillna(0).to_numpy(dtype=np.float32)
    vel_lon_valid = valid_df["delta_longitude"].fillna(0).to_numpy(dtype=np.float32)

    y_lat_train = train_df["target_delta_latitude"].to_numpy(dtype=np.float32) - vel_lat_train
    y_lon_train = train_df["target_delta_longitude"].to_numpy(dtype=np.float32) - vel_lon_train
    y_lat_valid = valid_df["target_delta_latitude"].to_numpy(dtype=np.float32) - vel_lat_valid
    y_lon_valid = valid_df["target_delta_longitude"].to_numpy(dtype=np.float32) - vel_lon_valid

    import xgboost as xgb

    def _train_one(y_train, y_valid, label):
        dtrain = _encode(train_df, medians, feature_cols)
        dtrain.set_label(y_train)
        dvalid = _encode(valid_df, medians, feature_cols)
        dvalid.set_label(y_valid)
        model = xgb.train(
            XGB_PARAMS,
            dtrain,
            num_boost_round=600,
            evals=[(dtrain, "train"), (dvalid, "valid")],
            early_stopping_rounds=40,
            verbose_eval=False,
        )
        logger.info("%s best_iteration=%d  score=%.6f", label, model.best_iteration, model.best_score)
        return model

    lat_model = _train_one(y_lat_train, y_lat_valid, "lat")
    lon_model = _train_one(y_lon_train, y_lon_valid, "lon")

    artifact = {
        "lat_model":    lat_model,
        "lon_model":    lon_model,
        "feature_cols": feature_cols,
        "medians":      medians,
        "trained_at":   datetime.now(tz=timezone.utc).isoformat(),
        "train_rows":   len(train_df),
    }

    tmp_path = XGB_MODEL_PATH.with_suffix(".tmp")
    with MODEL_FILE_LOCK:
        with tmp_path.open("wb") as f:
            pickle.dump(artifact, f)
        tmp_path.replace(XGB_MODEL_PATH)
    logger.info("XGBoost model saved to %s", XGB_MODEL_PATH)
    gc.collect()


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO)
    train()
