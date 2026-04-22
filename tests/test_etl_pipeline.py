from datetime import datetime, timedelta, timezone

import numpy as np
import pandas as pd
import pytest

from ais_etl.etl import pipeline
from ais_etl.etl.model import ModelRegistry


def _message(
    *,
    msg_id: int,
    mmsi: int = 230123000,
    minutes: int,
    latitude: float,
    longitude: float,
    sog: float = 10.0,
    cog: float = 90.0,
) -> dict:
    return {
        "id": msg_id,
        "ais_time": datetime(2026, 4, 22, 12, 0, tzinfo=timezone.utc)
        + timedelta(minutes=minutes),
        "mmsi": mmsi,
        "vessel_name": " Test Vessel ",
        "vessel_type": None,
        "latitude": latitude,
        "longitude": longitude,
        "sog": sog,
        "cog": cog,
        "heading": 90,
        "nav_status": 0,
    }


def test_clean_build_features_and_predict_constant_velocity():
    raw = pd.DataFrame(
        [
            _message(msg_id=1, minutes=0, latitude=60.100, longitude=24.900),
            _message(msg_id=2, minutes=1, latitude=60.101, longitude=24.902),
            _message(msg_id=2, minutes=1, latitude=60.101, longitude=24.902),
            _message(msg_id=3, minutes=2, latitude=60.103, longitude=24.905),
            _message(msg_id=4, minutes=3, latitude=91.000, longitude=24.900),
            _message(msg_id=5, minutes=4, latitude=60.104, longitude=24.906, sog=-1),
        ]
    )

    cleaned = pipeline.clean(raw)
    featured = pipeline.build_features(cleaned)
    predicted = pipeline.predict(featured, ModelRegistry("constant_velocity"))

    assert cleaned["id"].tolist() == [1, 2, 3]
    assert cleaned["vessel_name"].tolist() == ["Test Vessel", "Test Vessel", "Test Vessel"]
    assert cleaned["vessel_type"].tolist() == ["Unknown", "Unknown", "Unknown"]

    second = predicted.loc[predicted["id"] == 2].iloc[0]
    assert second["delta_time_sec"] == 60
    assert second["pred_next_latitude"] == pytest.approx(60.102)
    assert second["pred_next_longitude"] == pytest.approx(24.904)
    assert second["model_name"] == "constant_velocity"

    first = predicted.loc[predicted["id"] == 1].iloc[0]
    assert np.isnan(first["pred_next_latitude"])


def test_build_features_filters_stale_gaps():
    raw = pd.DataFrame(
        [
            _message(msg_id=1, minutes=0, latitude=60.100, longitude=24.900),
            _message(msg_id=2, minutes=20, latitude=60.101, longitude=24.902),
        ]
    )

    featured = pipeline.build_features(pipeline.clean(raw))

    assert featured["id"].tolist() == [1]


def test_load_writes_latest_prediction_per_source_message(monkeypatch):
    captured = {}

    def fake_execute_values(cursor, query, rows):
        captured["query"] = query
        captured["rows"] = rows

    class FakeCursor:
        def __enter__(self):
            return self

        def __exit__(self, exc_type, exc, tb):
            return False

    class FakeConnection:
        def __init__(self):
            self.commits = 0

        def cursor(self):
            return FakeCursor()

        def commit(self):
            self.commits += 1

    conn = FakeConnection()
    monkeypatch.setattr(pipeline, "execute_values", fake_execute_values)

    rows = pd.DataFrame(
        [
            {
                "id": 10,
                "mmsi": 230123000,
                "ais_time": datetime(2026, 4, 22, 12, 0, tzinfo=timezone.utc),
                "latitude": 60.1,
                "longitude": 24.9,
                "pred_next_latitude": 60.101,
                "pred_next_longitude": 24.901,
                "model_name": "constant_velocity",
            },
            {
                "id": 10,
                "mmsi": 230123000,
                "ais_time": datetime(2026, 4, 22, 12, 1, tzinfo=timezone.utc),
                "latitude": 60.2,
                "longitude": 25.0,
                "pred_next_latitude": 60.201,
                "pred_next_longitude": 25.001,
                "model_name": "constant_velocity",
            },
            {
                "id": 11,
                "mmsi": 230123000,
                "ais_time": datetime(2026, 4, 22, 12, 2, tzinfo=timezone.utc),
                "latitude": 60.3,
                "longitude": 25.1,
                "pred_next_latitude": np.nan,
                "pred_next_longitude": np.nan,
                "model_name": "constant_velocity",
            },
        ]
    )

    pipeline.load(conn, rows)

    assert conn.commits == 1
    assert "ON CONFLICT (ais_message_id) DO UPDATE" in captured["query"]
    assert captured["rows"] == [
        (
            10,
            230123000,
            datetime(2026, 4, 22, 12, 1, tzinfo=timezone.utc),
            60.2,
            25.0,
            60.201,
            25.001,
            "constant_velocity",
        )
    ]


def test_run_once_returns_summary_and_closes_connection(monkeypatch):
    class FakeConnection:
        def __init__(self):
            self.closed = False

        def close(self):
            self.closed = True

    conn = FakeConnection()
    raw = pd.DataFrame([{"id": 1}, {"id": 2}, {"id": 3}])
    cleaned = pd.DataFrame([{"id": 1}, {"id": 2}])
    featured = cleaned.copy()
    predicted = pd.DataFrame(
        [
            {"id": 1, "pred_next_latitude": 60.1},
            {"id": 2, "pred_next_latitude": np.nan},
        ]
    )

    monkeypatch.setattr(pipeline.psycopg2, "connect", lambda **kwargs: conn)
    monkeypatch.setattr(pipeline, "ensure_schema", lambda db_conn: None)
    monkeypatch.setattr(pipeline, "extract", lambda db_conn: raw)
    monkeypatch.setattr(pipeline, "clean", lambda df: cleaned)
    monkeypatch.setattr(pipeline, "build_features", lambda df: featured)
    monkeypatch.setattr(pipeline, "predict", lambda df, registry: predicted)
    monkeypatch.setattr(pipeline, "load", lambda db_conn, df: None)

    summary = pipeline.run_once(ModelRegistry("constant_velocity"))

    assert conn.closed is True
    assert summary["status"] == "ok"
    assert summary["extracted"] == 3
    assert summary["cleaned"] == 2
    assert summary["predicted"] == 1
    assert summary["elapsed_sec"] >= 0
    assert "timestamp" in summary
