"""
AIS ETL Pipeline
Extract → Clean → Feature Engineering → Predict → Store predictions
Runs on a schedule or on-demand.
"""
from __future__ import annotations

import gc
import logging
import time
from datetime import datetime, timezone, timedelta

import numpy as np
import pandas as pd
import psycopg2
from psycopg2.extras import execute_values

from .config import DB_CONFIG, ETL_CONFIG
from .model import ModelRegistry

logger = logging.getLogger(__name__)

MAX_GAP_SECONDS = ETL_CONFIG["max_gap_seconds"]


def extract(conn, lookback_seconds: int = ETL_CONFIG["lookback_seconds"]) -> pd.DataFrame:
    """Pull recent AIS messages from Postgres."""
    since = datetime.now(tz=timezone.utc) - timedelta(seconds=lookback_seconds)
    query = """
        SELECT
            m.id,
            m.ais_time,
            m.mmsi,
            v.name        AS vessel_name,
            v.vessel_type,
            m.latitude,
            m.longitude,
            m.sog,
            m.cog,
            m.heading,
            m.nav_status
        FROM ais_messages AS m
        LEFT JOIN vessels AS v ON v.mmsi = m.mmsi
        WHERE m.ais_time >= %(since)s
        ORDER BY m.mmsi, m.ais_time
    """
    with conn.cursor() as cur:
        cur.execute(query, {"since": since})
        rows = cur.fetchall()
        cols = [desc[0] for desc in cur.description]
    df = pd.DataFrame(rows, columns=cols)
    logger.info("Extracted %d rows (since %s)", len(df), since.isoformat())
    return df

def clean(df: pd.DataFrame) -> pd.DataFrame:
    """Normalize types, remove invalid records, deduplicate."""
    df = df.copy()

    df["ais_time"] = pd.to_datetime(df["ais_time"], utc=True, errors="coerce")
    for col in ["latitude", "longitude", "sog", "cog", "heading", "nav_status"]:
        df[col] = pd.to_numeric(df[col], errors="coerce")

    df["vessel_name"] = df["vessel_name"].fillna("Unknown").str.strip()
    df["vessel_type"] = df["vessel_type"].fillna("Unknown").str.strip()

    before = len(df)
    df = df.dropna(subset=["ais_time", "mmsi", "latitude", "longitude"])
    df = df.drop_duplicates(subset=["mmsi", "ais_time", "latitude", "longitude"])
    df = df[df["latitude"].between(-90, 90)]
    df = df[df["longitude"].between(-180, 180)]
    df = df[df["sog"].isna() | df["sog"].between(0, 60)]
    df = df.sort_values(["mmsi", "ais_time"]).reset_index(drop=True)

    logger.info("Cleaned: %d → %d rows", before, len(df))
    return df

def build_features(df: pd.DataFrame) -> pd.DataFrame:
    """Add lag features, deltas, rolling stats — same as the notebook."""
    df = df.copy()
    grp = df.groupby("mmsi", sort=False)

    df["prev_ais_time"]  = grp["ais_time"].shift(1)
    df["prev_latitude"]  = grp["latitude"].shift(1)
    df["prev_longitude"] = grp["longitude"].shift(1)
    df["prev_sog"]       = grp["sog"].shift(1)
    df["prev_cog"]       = grp["cog"].shift(1)

    df["prev2_latitude"]  = grp["latitude"].shift(2)
    df["prev2_longitude"] = grp["longitude"].shift(2)
    df["prev2_sog"]       = grp["sog"].shift(2)
    df["prev2_cog"]       = grp["cog"].shift(2)

    df["delta_time_sec"]  = (df["ais_time"] - df["prev_ais_time"]).dt.total_seconds()
    df["delta_latitude"]  = df["latitude"]  - df["prev_latitude"]
    df["delta_longitude"] = df["longitude"] - df["prev_longitude"]
    df["delta_sog"]       = df["sog"]       - df["prev_sog"]

    df["delta_latitude_lag2"]  = df["prev_latitude"]  - df["prev2_latitude"]
    df["delta_longitude_lag2"] = df["prev_longitude"] - df["prev2_longitude"]
    df["delta_sog_lag2"]       = df["prev_sog"]       - df["prev2_sog"]

    df["course_change_deg"] = ((df["cog"] - df["prev_cog"] + 180) % 360) - 180
    df["course_change_lag2_deg"] = ((df["prev_cog"] - df["prev2_cog"] + 180) % 360) - 180

    safe_dt = df["delta_time_sec"].replace(0, np.nan)
    df["acceleration_sog"]   = df["delta_sog"] / safe_dt
    df["time_distance_proxy"] = df["sog"].fillna(0) * df["delta_time_sec"].fillna(0)

    df["stationary_flag"]    = df["sog"].fillna(0).lt(1).astype("int8")
    df["rolling_mean_sog_3"] = grp["sog"].transform(lambda s: s.rolling(3, min_periods=1).mean())
    df["rolling_std_sog_3"]  = grp["sog"].transform(lambda s: s.rolling(3, min_periods=2).std())
    df["rolling_std_cog_3"]  = grp["cog"].transform(lambda s: s.rolling(3, min_periods=2).std())

    for col in ["acceleration_sog", "course_change_deg", "course_change_lag2_deg"]:
        df[col] = df[col].replace([np.inf, -np.inf], np.nan)

    df = df[df["delta_time_sec"].isna() | df["delta_time_sec"].le(MAX_GAP_SECONDS)]
    df = df.reset_index(drop=True)

    logger.info("Features built: %d rows", len(df))
    return df

def predict(df: pd.DataFrame, registry: ModelRegistry) -> pd.DataFrame:
    """Add predicted next lat/lon to each row using the active model."""
    df = df.copy()

    mask = df["delta_latitude"].notna() & df["delta_longitude"].notna()

    model = registry.get_active_model()
    preds = model.predict(df[mask])

    df.loc[mask, "pred_next_latitude"]  = preds["pred_next_latitude"]
    df.loc[mask, "pred_next_longitude"] = preds["pred_next_longitude"]
    df["model_name"] = model.name

    logger.info(
        "Predicted %d/%d rows with model '%s'",
        mask.sum(), len(df), model.name,
    )
    return df

def ensure_predictions_table(conn) -> None:
    with conn.cursor() as cur:
        cur.execute("""
            CREATE TABLE IF NOT EXISTS ais_predictions (
                id                  BIGSERIAL PRIMARY KEY,
                ais_message_id      BIGINT REFERENCES ais_messages(id),
                mmsi                BIGINT NOT NULL,
                ais_time            TIMESTAMPTZ NOT NULL,
                latitude            DOUBLE PRECISION NOT NULL,
                longitude           DOUBLE PRECISION NOT NULL,
                pred_next_latitude  DOUBLE PRECISION,
                pred_next_longitude DOUBLE PRECISION,
                model_name          TEXT,
                created_at          TIMESTAMPTZ NOT NULL DEFAULT NOW(),
                UNIQUE (mmsi, ais_time)
            );
            CREATE INDEX IF NOT EXISTS idx_ais_pred_mmsi ON ais_predictions(mmsi);
            CREATE INDEX IF NOT EXISTS idx_ais_pred_time ON ais_predictions(ais_time DESC);
        """)
        conn.commit()


def load(conn, df: pd.DataFrame) -> None:
    """Upsert predictions into ais_predictions table."""
    pred_df = df[df["pred_next_latitude"].notna()].copy()
    if pred_df.empty:
        logger.warning("No predictions to load.")
        return
    
    pred_df = (
        pred_df
        .sort_values("ais_time")
        .drop_duplicates(subset=["mmsi", "ais_time"], keep="last")
    )

    rows = [
        (
            row.get("id"),      
            int(row["mmsi"]),
            row["ais_time"],
            float(row["latitude"]),
            float(row["longitude"]),
            float(row["pred_next_latitude"]),
            float(row["pred_next_longitude"]),
            str(row.get("model_name", "unknown")),
        )
        for _, row in pred_df.iterrows()
        if pd.notna(row["mmsi"]) and pd.notna(row["ais_time"])
    ]

    with conn.cursor() as cur:
        execute_values(
            cur,
            """
            INSERT INTO ais_predictions
                (ais_message_id, mmsi, ais_time, latitude, longitude,
                 pred_next_latitude, pred_next_longitude, model_name)
            VALUES %s
            ON CONFLICT (mmsi, ais_time) DO UPDATE SET
                pred_next_latitude  = EXCLUDED.pred_next_latitude,
                pred_next_longitude = EXCLUDED.pred_next_longitude,
                model_name          = EXCLUDED.model_name,
                created_at          = NOW()
            """,
            rows,
        )
        conn.commit()
    logger.info("Loaded %d prediction rows", len(rows))

def run_once(registry: ModelRegistry) -> dict:
    """Run one full ETL cycle. Returns a summary dict."""
    t0 = time.perf_counter()
    conn = psycopg2.connect(**DB_CONFIG)
    try:
        ensure_predictions_table(conn)

        raw      = extract(conn)
        cleaned  = clean(raw)
        featured = build_features(cleaned)
        predicted = predict(featured, registry)
        load(conn, predicted)

        elapsed = time.perf_counter() - t0
        summary = {
            "status": "ok",
            "extracted": len(raw),
            "cleaned": len(cleaned),
            "predicted": int(predicted["pred_next_latitude"].notna().sum()),
            "elapsed_sec": round(elapsed, 2),
            "timestamp": datetime.now(tz=timezone.utc).isoformat(),
        }
        logger.info("ETL cycle done: %s", summary)
        return summary
    finally:
        conn.close()
        gc.collect()


def run_loop(registry: ModelRegistry, interval_seconds: int = ETL_CONFIG["interval_seconds"]) -> None:
    """Run ETL cycles forever, sleeping between runs."""
    logger.info("ETL loop started. Interval: %ds", interval_seconds)
    while True:
        try:
            run_once(registry)
        except Exception as exc:
            logger.error("ETL cycle failed: %s", exc, exc_info=True)
        time.sleep(interval_seconds)
