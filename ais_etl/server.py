"""
FastAPI server:
  GET /api/data     — query collected AIS data with optional CSV download
  GET /api/vessels  — latest position + prediction per vessel
  GET /api/status   — last ETL run summary
  POST /api/train   — trigger model retraining
  GET /            — serve the map dashboard
"""
from __future__ import annotations

import io
import logging
import threading
from datetime import datetime
from typing import Any

import numpy as np

import psycopg2
import pandas as pd
from fastapi import FastAPI, HTTPException, Query
from fastapi.responses import HTMLResponse, JSONResponse, StreamingResponse

from ais_etl.etl.config import DB_CONFIG, ETL_CONFIG
from ais_etl.dashboard_page import DASHBOARD_HTML
from ais_etl.etl.model import ModelRegistry
from ais_etl.etl.pipeline import ensure_schema, run_once
from ais_etl.etl.trainer import TRAINING_LOCK, train as run_train

logger = logging.getLogger(__name__)

app = FastAPI(title="AIS ETL Dashboard")

registry     = ModelRegistry()
_last_status: dict[str, Any] = {}
_status_lock = threading.Lock()


def set_last_status(status: dict[str, Any]) -> None:
    global _last_status
    with _status_lock:
        _last_status = dict(status)


def get_last_status() -> dict[str, Any]:
    with _status_lock:
        return dict(_last_status)


def _parse_timestamp(value: str | None, field_name: str) -> datetime | None:
    if value is None:
        return None

    parsed = pd.to_datetime(value, utc=True, errors="coerce")
    if pd.isna(parsed):
        raise HTTPException(
            status_code=400,
            detail=f"Invalid '{field_name}' timestamp. Use ISO 8601 format, for example 2026-04-13T12:00:00Z.",
        )
    return parsed.to_pydatetime()


@app.get("/api/data")
def get_data(
    mmsi: int | None = Query(default=None, description="Filter by specific vessel MMSI."),
    start: str | None = Query(default=None, description="UTC start time in ISO 8601 format."),
    end: str | None = Query(default=None, description="UTC end time in ISO 8601 format."),
    limit: int = Query(default=1000, ge=1, le=50000, description="Maximum number of rows to return."),
    output: str = Query(default="json", alias="format", pattern="^(json|csv)$", description="Response format: json or csv."),
):
    """Query collected AIS data with optional vessel/time filters and JSON or CSV output."""
    start_ts = _parse_timestamp(start, "start")
    end_ts = _parse_timestamp(end, "end")

    if start_ts and end_ts and start_ts > end_ts:
        raise HTTPException(status_code=400, detail="'start' must be earlier than or equal to 'end'.")

    conditions: list[str] = []
    params: list[Any] = []

    if mmsi is not None:
        conditions.append("m.mmsi = %s")
        params.append(mmsi)
    if start_ts is not None:
        conditions.append("m.ais_time >= %s")
        params.append(start_ts)
    if end_ts is not None:
        conditions.append("m.ais_time <= %s")
        params.append(end_ts)

    where_sql = f"WHERE {' AND '.join(conditions)}" if conditions else ""

    conn = psycopg2.connect(**DB_CONFIG)
    try:
        ensure_schema(conn)
        query = f"""
        SELECT
            m.id AS ais_message_id,
            m.ais_time,
            m.mmsi,
            v.name AS vessel_name,
            v.vessel_type,
            m.latitude,
            m.longitude,
            m.sog,
            m.cog,
            m.heading,
            m.nav_status,
            p.pred_next_latitude,
            p.pred_next_longitude,
            p.model_name,
            CASE
                WHEN p.pred_next_latitude IS NOT NULL THEN p.pred_next_latitude - m.latitude
                ELSE NULL
            END AS pred_delta_latitude,
            CASE
                WHEN p.pred_next_longitude IS NOT NULL THEN p.pred_next_longitude - m.longitude
                ELSE NULL
            END AS pred_delta_longitude
        FROM ais_messages m
        LEFT JOIN vessels v
            ON v.mmsi = m.mmsi
        LEFT JOIN ais_predictions p
            ON p.ais_message_id = m.id
        {where_sql}
        ORDER BY m.ais_time DESC, m.id DESC
        LIMIT %s
        """
        params.append(limit)

        with conn.cursor() as cur:
            cur.execute(query, params)
            rows = cur.fetchall()
            cols = [desc[0] for desc in cur.description]
        df = pd.DataFrame(rows, columns=cols)
    finally:
        conn.close()

    if df.empty:
        if output == "csv":
            buffer = io.StringIO()
            df.to_csv(buffer, index=False)
            filename = "ais_data_empty.csv"
            return StreamingResponse(
                iter([buffer.getvalue()]),
                media_type="text/csv",
                headers={"Content-Disposition": f'attachment; filename="{filename}"'},
            )
        return JSONResponse(
            {
                "filters": {
                    "mmsi": mmsi,
                    "start": start,
                    "end": end,
                    "limit": limit,
                },
                "rows": [],
            }
        )

    df["ais_time"] = df["ais_time"].astype(str)
    df = df.replace([np.inf, -np.inf], None)
    df = df.astype(object).where(pd.notnull(df), None)

    if output == "csv":
        buffer = io.StringIO()
        df.to_csv(buffer, index=False)
        filename_parts = ["ais_data"]
        if mmsi is not None:
            filename_parts.append(f"mmsi_{mmsi}")
        if start:
            filename_parts.append("from_filtered")
        if end:
            filename_parts.append("to_filtered")
        filename = "_".join(filename_parts) + ".csv"
        return StreamingResponse(
            iter([buffer.getvalue()]),
            media_type="text/csv",
            headers={"Content-Disposition": f'attachment; filename="{filename}"'},
        )

    return JSONResponse(
        {
            "filters": {
                "mmsi": mmsi,
                "start": start,
                "end": end,
                "limit": limit,
            },
            "rows": df.to_dict(orient="records"),
        }
    )

@app.get("/api/vessels")
def get_vessels():
    """Return the latest position + prediction for every active vessel."""
    conn = psycopg2.connect(**DB_CONFIG)
    try:
        ensure_schema(conn)
        query = """
        WITH ranked_predictions AS (
            SELECT
                p.id,
                p.ais_message_id,
                p.mmsi,
                p.ais_time,
                p.latitude,
                p.longitude,
                p.pred_next_latitude,
                p.pred_next_longitude,
                p.model_name,
                LAG(p.ais_time) OVER (
                    PARTITION BY p.mmsi
                    ORDER BY p.ais_time, p.id
                ) AS prev_ais_time,
                ROW_NUMBER() OVER (
                    PARTITION BY p.mmsi
                    ORDER BY p.ais_time DESC, p.id DESC
                ) AS row_num
            FROM ais_predictions p
        )
        SELECT
            rp.mmsi,
            v.name          AS vessel_name,
            v.vessel_type,
            rp.latitude,
            rp.longitude,
            rp.pred_next_latitude,
            rp.pred_next_longitude,
            rp.model_name,
            rp.ais_time,
            m.sog,
            m.cog,
            m.heading,
            m.nav_status,
            EXTRACT(EPOCH FROM (rp.ais_time - rp.prev_ais_time)) AS delta_time_sec
        FROM ranked_predictions rp
        LEFT JOIN vessels v      ON v.mmsi = rp.mmsi
        LEFT JOIN ais_messages m ON m.id = rp.ais_message_id
        WHERE rp.row_num = 1
        """
        with conn.cursor() as cur:
            cur.execute(query)
            rows = cur.fetchall()
            cols = [desc[0] for desc in cur.description]
        df = pd.DataFrame(rows, columns=cols)
    finally:
        conn.close()

    if df.empty:
        return JSONResponse({"vessels": []})

    df["ais_time"] = df["ais_time"].astype(str)

    df["delta_time_sec"] = pd.to_numeric(df["delta_time_sec"], errors="coerce")
    df = df.replace([np.inf, -np.inf], None)
    df = df.astype(object).where(pd.notnull(df), None)

    records = df.to_dict(orient="records")

    return JSONResponse({"vessels": records})


@app.get("/api/status")
def get_status():
    return JSONResponse(get_last_status() or {"status": "no run yet"})


@app.post("/api/run")
def trigger_run():
    """Run one ETL cycle synchronously (for manual trigger / testing)."""
    try:
        status = run_once(registry)
        set_last_status(status)
        return JSONResponse(status)
    except Exception as exc:
        raise HTTPException(status_code=500, detail=str(exc))


@app.post("/api/train")
def trigger_train():
    """Kick off model retraining in a background thread."""
    if not ETL_CONFIG["enable_training"]:
        return JSONResponse({"status": "training disabled"}, status_code=409)

    if not TRAINING_LOCK.acquire(blocking=False):
        return JSONResponse({"status": "training already in progress"}, status_code=409)

    def _do_train():
        try:
            run_train()
        except Exception as exc:
            logger.error("Training failed: %s", exc, exc_info=True)
        finally:
            TRAINING_LOCK.release()

    threading.Thread(target=_do_train, daemon=True).start()
    return JSONResponse({"status": "training started"})

@app.get("/", response_class=HTMLResponse)
def dashboard():
    return HTMLResponse(DASHBOARD_HTML)
