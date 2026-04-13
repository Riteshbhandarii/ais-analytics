"""
FastAPI server:
  GET /api/data     - query collected AIS data with optional CSV download
  GET /api/vessels  - latest position + prediction per vessel
  GET /api/status   - last ETL run summary
  POST /api/run     - trigger a manual ETL cycle
  POST /api/train   - trigger model retraining
  GET /             - serve the map dashboard
"""
from __future__ import annotations

import logging
import threading
from typing import Any

from fastapi import FastAPI, HTTPException, Query
from fastapi.responses import HTMLResponse, JSONResponse

from ais_etl.dashboard_page import DASHBOARD_HTML
from ais_etl.etl.config import ETL_CONFIG
from ais_etl.etl.model import ModelRegistry
from ais_etl.etl.pipeline import run_once
from ais_etl.etl.trainer import TRAINING_LOCK, train as run_train
from ais_etl.server_data import get_data_response, get_vessels_response

logger = logging.getLogger(__name__)

app = FastAPI(title="AIS ETL Dashboard")

registry = ModelRegistry()
_last_status: dict[str, Any] = {}
_status_lock = threading.Lock()


def set_last_status(status: dict[str, Any]) -> None:
    global _last_status
    with _status_lock:
        _last_status = dict(status)


def get_last_status() -> dict[str, Any]:
    with _status_lock:
        return dict(_last_status)


@app.get("/api/data")
def get_data(
    mmsi: int | None = Query(default=None, description="Filter by specific vessel MMSI."),
    start: str | None = Query(default=None, description="UTC start time in ISO 8601 format."),
    end: str | None = Query(default=None, description="UTC end time in ISO 8601 format."),
    limit: int = Query(default=1000, ge=1, le=50000, description="Maximum number of rows to return."),
    output: str = Query(default="json", alias="format", pattern="^(json|csv)$", description="Response format: json or csv."),
):
    return get_data_response(mmsi=mmsi, start=start, end=end, limit=limit, output=output)


@app.get("/api/vessels")
def get_vessels():
    return get_vessels_response()


@app.get("/api/status")
def get_status():
    return JSONResponse(get_last_status() or {"status": "no run yet"})


@app.post("/api/run")
def trigger_run():
    try:
        status = run_once(registry)
        set_last_status(status)
        return JSONResponse(status)
    except Exception as exc:
        raise HTTPException(status_code=500, detail=str(exc))


@app.post("/api/train")
def trigger_train():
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
