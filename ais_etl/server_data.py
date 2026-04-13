"""Database-backed response builders for the AIS dashboard API."""

from __future__ import annotations

import io
from datetime import datetime, timedelta, timezone
from typing import Any

import numpy as np
import pandas as pd
import psycopg2
from fastapi import HTTPException
from fastapi.responses import JSONResponse, StreamingResponse

from ais_etl.etl.config import DB_CONFIG, ETL_CONFIG
from ais_etl.etl.pipeline import ensure_schema

SUSPICIOUS_TRACK_WINDOW_SECONDS = 5 * 60
SUSPICIOUS_TRACK_MAX_SPAN_DEGREES = 0.02
SUSPICIOUS_TRACK_FAST_SOG = 25.0
SUSPICIOUS_TRACK_COG_SWING_DEGREES = 120.0
MOORED_FAST_SOG = 3.0


def _parse_timestamp(value: str | None, field_name: str):
    if value is None:
        return None

    parsed = pd.to_datetime(value, utc=True, errors="coerce")
    if pd.isna(parsed):
        raise HTTPException(
            status_code=400,
            detail=f"Invalid '{field_name}' timestamp. Use ISO 8601 format, for example 2026-04-13T12:00:00Z.",
        )
    return parsed.to_pydatetime()


def get_data_response(
    *,
    mmsi: int | None,
    start: str | None,
    end: str | None,
    limit: int,
    output: str,
):
    """Query collected AIS rows with optional vessel/time filters."""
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

    return _build_data_response(
        df=df,
        output=output,
        mmsi=mmsi,
        start=start,
        end=end,
        limit=limit,
    )


def get_vessels_response():
    """Return the latest position and prediction row for each active vessel."""
    active_since = datetime.now(tz=timezone.utc) - timedelta(seconds=ETL_CONFIG["lookback_seconds"])
    suspicious_since = datetime.now(tz=timezone.utc) - timedelta(seconds=SUSPICIOUS_TRACK_WINDOW_SECONDS)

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
            WHERE p.ais_time >= %s
        ),
        recent_motion AS (
            SELECT
                m.mmsi,
                COUNT(*) AS sample_count,
                MAX(m.sog) AS max_sog,
                MIN(m.latitude) AS min_latitude,
                MAX(m.latitude) AS max_latitude,
                MIN(m.longitude) AS min_longitude,
                MAX(m.longitude) AS max_longitude,
                MIN(m.cog) FILTER (WHERE m.cog IS NOT NULL) AS min_cog,
                MAX(m.cog) FILTER (WHERE m.cog IS NOT NULL) AS max_cog,
                BOOL_OR(COALESCE(m.nav_status, -1) = 5 AND COALESCE(m.sog, 0) >= %s) AS has_moored_fast
            FROM ais_messages m
            WHERE m.ais_time >= %s
            GROUP BY m.mmsi
        )
        SELECT
            rp.mmsi,
            v.name AS vessel_name,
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
            EXTRACT(EPOCH FROM (rp.ais_time - rp.prev_ais_time)) AS delta_time_sec,
            rm.sample_count,
            rm.max_sog,
            rm.min_latitude,
            rm.max_latitude,
            rm.min_longitude,
            rm.max_longitude,
            rm.min_cog,
            rm.max_cog,
            rm.has_moored_fast
        FROM ranked_predictions rp
        LEFT JOIN vessels v ON v.mmsi = rp.mmsi
        LEFT JOIN ais_messages m ON m.id = rp.ais_message_id
        LEFT JOIN recent_motion rm ON rm.mmsi = rp.mmsi
        WHERE rp.row_num = 1
        """
        with conn.cursor() as cur:
            cur.execute(query, (active_since, MOORED_FAST_SOG, suspicious_since))
            rows = cur.fetchall()
            cols = [desc[0] for desc in cur.description]
        df = pd.DataFrame(rows, columns=cols)
    finally:
        conn.close()

    if df.empty:
        return JSONResponse({"vessels": []})

    df = _filter_suspicious_live_tracks(df)
    df["ais_time"] = df["ais_time"].astype(str)
    df["delta_time_sec"] = pd.to_numeric(df["delta_time_sec"], errors="coerce")
    df = df.replace([np.inf, -np.inf], None)
    df = df.astype(object).where(pd.notnull(df), None)

    return JSONResponse({"vessels": df.to_dict(orient="records")})


def _filter_suspicious_live_tracks(df: pd.DataFrame) -> pd.DataFrame:
    """Drop obviously invalid live AIS tracks before serving the dashboard."""
    if df.empty:
        return df

    filtered = df.copy()
    numeric_cols = [
        "sog",
        "nav_status",
        "sample_count",
        "max_sog",
        "min_latitude",
        "max_latitude",
        "min_longitude",
        "max_longitude",
        "min_cog",
        "max_cog",
    ]
    for col in numeric_cols:
        filtered[col] = pd.to_numeric(filtered[col], errors="coerce")

    filtered["lat_span"] = filtered["max_latitude"] - filtered["min_latitude"]
    filtered["lon_span"] = filtered["max_longitude"] - filtered["min_longitude"]
    filtered["cog_span"] = filtered["max_cog"] - filtered["min_cog"]
    filtered["has_moored_fast"] = filtered["has_moored_fast"].eq(True)

    suspicious_compact_fast_track = (
        filtered["sample_count"].ge(4)
        & filtered["max_sog"].ge(SUSPICIOUS_TRACK_FAST_SOG)
        & filtered["lat_span"].le(SUSPICIOUS_TRACK_MAX_SPAN_DEGREES)
        & filtered["lon_span"].le(SUSPICIOUS_TRACK_MAX_SPAN_DEGREES)
        & filtered["cog_span"].ge(SUSPICIOUS_TRACK_COG_SWING_DEGREES)
    )
    suspicious_moored_fast = (
        filtered["has_moored_fast"]
        | ((filtered["nav_status"] == 5) & filtered["sog"].ge(MOORED_FAST_SOG))
    )

    keep_mask = ~(suspicious_compact_fast_track | suspicious_moored_fast)
    return filtered.loc[keep_mask].drop(
        columns=[
            "sample_count",
            "max_sog",
            "min_latitude",
            "max_latitude",
            "min_longitude",
            "max_longitude",
            "min_cog",
            "max_cog",
            "has_moored_fast",
            "lat_span",
            "lon_span",
            "cog_span",
        ],
        errors="ignore",
    ).reset_index(drop=True)


def _build_data_response(
    *,
    df: pd.DataFrame,
    output: str,
    mmsi: int | None,
    start: str | None,
    end: str | None,
    limit: int,
):
    filters = {
        "mmsi": mmsi,
        "start": start,
        "end": end,
        "limit": limit,
    }

    if df.empty:
        if output == "csv":
            return _csv_response(df, filename="ais_data_empty.csv")
        return JSONResponse({"filters": filters, "rows": []})

    df["ais_time"] = df["ais_time"].astype(str)
    df = df.replace([np.inf, -np.inf], None)
    df = df.astype(object).where(pd.notnull(df), None)

    if output == "csv":
        filename_parts = ["ais_data"]
        if mmsi is not None:
            filename_parts.append(f"mmsi_{mmsi}")
        if start:
            filename_parts.append("from_filtered")
        if end:
            filename_parts.append("to_filtered")
        return _csv_response(df, filename="_".join(filename_parts) + ".csv")

    return JSONResponse({"filters": filters, "rows": df.to_dict(orient="records")})


def _csv_response(df: pd.DataFrame, *, filename: str):
    buffer = io.StringIO()
    df.to_csv(buffer, index=False)
    return StreamingResponse(
        iter([buffer.getvalue()]),
        media_type="text/csv",
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )
