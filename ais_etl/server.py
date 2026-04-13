"""
FastAPI server:
  GET /api/vessels  — latest position + prediction per vessel
  GET /api/status   — last ETL run summary
  POST /api/train   — trigger model retraining
  GET /            — serve the map dashboard
"""
from __future__ import annotations

import logging
import threading
from typing import Any

import numpy as np

import psycopg2
import pandas as pd
from fastapi import FastAPI, HTTPException
from fastapi.responses import HTMLResponse, JSONResponse

from ais_etl.etl.config import DB_CONFIG, ETL_CONFIG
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

DASHBOARD_HTML = """<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="UTF-8">
<meta name="viewport" content="width=device-width, initial-scale=1.0">
<title>AIS Analytics Dashboard</title>
<link rel="preconnect" href="https://fonts.googleapis.com">
<link rel="preconnect" href="https://fonts.gstatic.com" crossorigin>
<link href="https://fonts.googleapis.com/css2?family=IBM+Plex+Sans:wght@400;500;600;700&family=IBM+Plex+Mono:wght@400;500&display=swap" rel="stylesheet">
<link rel="stylesheet" href="https://unpkg.com/leaflet@1.9.4/dist/leaflet.css"/>
<script src="https://unpkg.com/leaflet@1.9.4/dist/leaflet.js"></script>
<style>
  :root {
    --ink: #102736;
    --ink-soft: #4d6472;
    --sea: #0f536c;
    --sea-deep: #123246;
    --foam: #f5f1e8;
    --mist: #e7eef0;
    --panel: rgba(255, 252, 246, 0.92);
    --panel-border: rgba(16, 39, 54, 0.12);
    --accent: #0b7285;
    --accent-soft: #d8edf1;
    --signal: #d97745;
    --success: #2d8a5b;
    --warn: #c97b1b;
    --shadow: 0 24px 60px rgba(15, 38, 52, 0.16);
    --radius-lg: 24px;
    --radius-md: 18px;
    --radius-sm: 12px;
  }

  * { box-sizing: border-box; }

  html, body { height: 100%; margin: 0; }

  body {
    font-family: 'IBM Plex Sans', sans-serif;
    color: var(--ink);
    background:
      radial-gradient(circle at top left, rgba(11, 114, 133, 0.15), transparent 28%),
      radial-gradient(circle at top right, rgba(217, 119, 69, 0.11), transparent 26%),
      linear-gradient(180deg, #edf3f4 0%, var(--foam) 52%, #e4ecef 100%);
  }

  .page-shell {
    min-height: 100vh;
    padding: 22px;
    display: grid;
    grid-template-columns: 320px minmax(0, 1fr) 320px;
    gap: 18px;
  }

  .stack {
    display: flex;
    flex-direction: column;
    gap: 18px;
    min-height: 0;
  }

  .panel {
    background: var(--panel);
    border: 1px solid var(--panel-border);
    border-radius: var(--radius-lg);
    box-shadow: var(--shadow);
    backdrop-filter: blur(18px);
  }

  .hero-panel {
    padding: 24px;
    background:
      linear-gradient(160deg, rgba(18, 50, 70, 0.96), rgba(11, 114, 133, 0.88)),
      var(--panel);
    color: #f7fafb;
  }

  .eyebrow {
    font-size: 0.74rem;
    letter-spacing: 0.18em;
    text-transform: uppercase;
    font-weight: 600;
    color: rgba(247, 250, 251, 0.72);
    margin-bottom: 12px;
  }

  .hero-panel h1 {
    margin: 0 0 10px;
    font-size: clamp(1.9rem, 3vw, 2.6rem);
    line-height: 1.05;
    max-width: 11ch;
  }

  .hero-copy {
    margin: 0;
    color: rgba(247, 250, 251, 0.82);
    font-size: 0.98rem;
    line-height: 1.55;
  }

  .metric-grid {
    margin-top: 22px;
    display: grid;
    grid-template-columns: repeat(2, minmax(0, 1fr));
    gap: 12px;
  }

  .metric-card {
    background: rgba(255, 255, 255, 0.1);
    border: 1px solid rgba(255, 255, 255, 0.12);
    border-radius: var(--radius-md);
    padding: 14px 15px;
    min-height: 104px;
  }

  .metric-card span,
  .metric-card small {
    display: block;
  }

  .metric-card span {
    font-size: 0.78rem;
    text-transform: uppercase;
    letter-spacing: 0.12em;
    color: rgba(247, 250, 251, 0.68);
    margin-bottom: 10px;
  }

  .metric-card strong {
    display: block;
    font-size: 1.6rem;
    line-height: 1.05;
    margin-bottom: 6px;
  }

  .model-value {
    font-size: 1.18rem;
    line-height: 1.15;
    letter-spacing: -0.01em;
    overflow-wrap: anywhere;
  }

  .metric-card small {
    color: rgba(247, 250, 251, 0.74);
    line-height: 1.4;
    font-size: 0.8rem;
  }

  .metric-card.emphasis {
    background: rgba(255, 255, 255, 0.18);
  }

  .button-row {
    margin-top: 18px;
    display: grid;
    grid-template-columns: repeat(3, minmax(0, 1fr));
    gap: 10px;
  }

  .btn {
    appearance: none;
    border: 0;
    border-radius: 999px;
    padding: 11px 14px;
    font: inherit;
    font-size: 0.88rem;
    font-weight: 600;
    cursor: pointer;
    transition: transform 140ms ease, box-shadow 140ms ease, opacity 140ms ease;
  }

  .btn:hover { transform: translateY(-1px); }
  .btn:disabled { opacity: 0.6; cursor: wait; transform: none; }
  .btn-primary { background: #f7fafb; color: var(--sea-deep); box-shadow: inset 0 0 0 1px rgba(16, 39, 54, 0.1); }
  .btn-secondary { background: rgba(255, 255, 255, 0.14); color: #f7fafb; box-shadow: inset 0 0 0 1px rgba(255, 255, 255, 0.14); }

  .section-panel {
    padding: 20px 22px;
  }

  .section-head {
    display: flex;
    align-items: center;
    justify-content: space-between;
    gap: 14px;
    margin-bottom: 16px;
  }

  .section-head h2,
  .section-head h3 {
    margin: 0;
    font-size: 1rem;
    font-weight: 700;
  }

  .section-label {
    font-size: 0.74rem;
    letter-spacing: 0.14em;
    text-transform: uppercase;
    color: var(--ink-soft);
    font-weight: 600;
  }

  .status-table,
  .detail-grid {
    display: grid;
    gap: 10px;
  }

  .status-row,
  .detail-row {
    display: flex;
    align-items: baseline;
    justify-content: space-between;
    gap: 14px;
    border-bottom: 1px solid rgba(16, 39, 54, 0.08);
    padding-bottom: 10px;
  }

  .status-row:last-child,
  .detail-row:last-child {
    border-bottom: 0;
    padding-bottom: 0;
  }

  .status-row span,
  .detail-row span {
    color: var(--ink-soft);
    font-size: 0.9rem;
  }

  .status-row strong,
  .detail-row strong {
    text-align: right;
    font-weight: 600;
    font-size: 0.92rem;
    overflow-wrap: anywhere;
  }

  .legend {
    display: grid;
    gap: 12px;
  }

  .legend-item {
    display: flex;
    align-items: center;
    gap: 12px;
    font-size: 0.9rem;
    color: var(--ink-soft);
  }

  .swatch {
    width: 14px;
    height: 14px;
    border-radius: 999px;
    box-shadow: inset 0 0 0 1px rgba(16, 39, 54, 0.15);
  }

  .track-demo {
    width: 28px;
    height: 0;
    border-top: 3px dashed var(--signal);
  }

  .map-panel {
    display: grid;
    grid-template-rows: auto minmax(480px, 1fr) auto;
    min-height: calc(100vh - 44px);
    overflow: hidden;
  }

  .map-toolbar,
  .map-footer {
    padding: 18px 22px;
    display: flex;
    align-items: center;
    justify-content: space-between;
    gap: 16px;
  }

  .map-toolbar {
    border-bottom: 1px solid rgba(16, 39, 54, 0.08);
  }

  .map-toolbar h2 {
    margin: 4px 0 0;
    font-size: 1.35rem;
  }

  .map-subtitle {
    margin: 0;
    color: var(--ink-soft);
    font-size: 0.92rem;
  }

  .capsule-group {
    display: flex;
    flex-wrap: wrap;
    justify-content: flex-end;
    gap: 10px;
  }

  .capsule {
    padding: 8px 12px;
    border-radius: 999px;
    background: rgba(11, 114, 133, 0.09);
    color: var(--sea-deep);
    font-size: 0.83rem;
    font-weight: 600;
    white-space: nowrap;
  }

  .capsule.subtle {
    background: rgba(16, 39, 54, 0.06);
    color: var(--ink-soft);
  }

  #map {
    min-height: 480px;
    width: 100%;
  }

  .map-footer {
    border-top: 1px solid rgba(16, 39, 54, 0.08);
    font-size: 0.86rem;
    color: var(--ink-soft);
  }

  #status-bar {
    font-family: 'IBM Plex Mono', monospace;
    color: var(--sea-deep);
    font-size: 0.79rem;
  }

  .detail-panel h3 {
    margin: 0;
    font-size: 1.35rem;
  }

  .detail-subtitle {
    margin-top: 6px;
    color: var(--ink-soft);
    font-size: 0.92rem;
  }

  .detail-content {
    display: flex;
    flex-direction: column;
    gap: 18px;
  }

  .detail-pills {
    display: flex;
    flex-wrap: wrap;
    gap: 8px;
  }

  .detail-pill {
    display: inline-flex;
    align-items: center;
    padding: 7px 11px;
    border-radius: 999px;
    background: rgba(11, 114, 133, 0.08);
    color: var(--sea-deep);
    font-size: 0.8rem;
    font-weight: 600;
    line-height: 1;
  }

  .detail-section-title {
    font-size: 0.73rem;
    letter-spacing: 0.14em;
    text-transform: uppercase;
    color: var(--ink-soft);
    font-weight: 700;
    margin-top: 2px;
  }

  .detail-empty {
    color: var(--ink-soft);
    line-height: 1.6;
    font-size: 0.96rem;
  }

  .route-note {
    padding: 14px 16px;
    border-radius: var(--radius-md);
    background: linear-gradient(135deg, rgba(216, 237, 241, 0.9), rgba(255, 252, 246, 0.95));
    border: 1px solid rgba(11, 114, 133, 0.12);
    color: var(--sea-deep);
    font-size: 0.9rem;
    line-height: 1.5;
  }

  .pipeline-strip {
    display: grid;
    gap: 10px;
  }

  .pipeline-step {
    display: grid;
    grid-template-columns: 34px minmax(0, 1fr);
    gap: 12px;
    align-items: start;
  }

  .step-index {
    width: 34px;
    height: 34px;
    border-radius: 10px;
    display: grid;
    place-items: center;
    background: rgba(11, 114, 133, 0.1);
    color: var(--sea-deep);
    font-size: 0.86rem;
    font-weight: 700;
  }

  .pipeline-step strong {
    display: block;
    margin-bottom: 3px;
    font-size: 0.92rem;
  }

  .pipeline-step p {
    margin: 0;
    color: var(--ink-soft);
    font-size: 0.88rem;
    line-height: 1.45;
  }

  .leaflet-popup-content-wrapper,
  .leaflet-popup-tip {
    background: rgba(255, 252, 246, 0.95);
    color: var(--ink);
  }

  .leaflet-control-zoom a {
    color: var(--sea-deep);
  }

  .hidden { display: none; }

  @media (max-width: 1280px) {
    .page-shell {
      grid-template-columns: 300px minmax(0, 1fr);
    }

    .detail-column {
      grid-column: 1 / -1;
      display: grid;
      grid-template-columns: repeat(2, minmax(0, 1fr));
      gap: 18px;
    }

    .map-panel {
      min-height: 760px;
    }
  }

  @media (max-width: 920px) {
    .page-shell {
      grid-template-columns: 1fr;
      padding: 14px;
    }

    .detail-column {
      grid-template-columns: 1fr;
    }

    .map-panel {
      min-height: 72vh;
      grid-template-rows: auto minmax(420px, 1fr) auto;
    }

    .map-toolbar,
    .map-footer {
      flex-direction: column;
      align-items: flex-start;
    }

    .capsule-group {
      justify-content: flex-start;
    }

    .button-row,
    .metric-grid {
      grid-template-columns: 1fr;
    }
  }
</style>
</head>
<body>
<div class="page-shell">
  <aside class="stack">
    <section class="panel hero-panel">
      <div class="eyebrow">AIS Analytics</div>
      <h1>Live Vessel Tracking And Forecasting</h1>
      <p class="hero-copy">Digitraffic live feed flows into PostgreSQL, the ETL pipeline generates the latest motion features, and the dashboard overlays constant-velocity predictions for active vessels.</p>
      <div class="metric-grid">
        <div class="metric-card emphasis">
          <span>Active vessels</span>
          <strong id="vessel-count">0</strong>
          <small id="freshness-chip">Waiting for the first live refresh.</small>
        </div>
        <div class="metric-card">
          <span>Predicted tracks</span>
          <strong id="prediction-count">0</strong>
          <small id="prediction-note">Fresh forecast overlays on the map.</small>
        </div>
        <div class="metric-card">
          <span>Prediction algorithm</span>
          <strong id="model-badge" class="model-value">Constant Velocity</strong>
          <small id="model-note">Rule-based deployed algorithm.</small>
        </div>
        <div class="metric-card">
          <span>Last ETL run</span>
          <strong id="etl-summary">No run yet</strong>
          <small id="etl-duration">Scheduled or manual execution status.</small>
        </div>
      </div>
      <div class="button-row">
        <button class="btn btn-primary" id="etl-button" onclick="runEtl()">Run ETL</button>
        <button class="btn btn-secondary" id="train-button" onclick="triggerTrain()">Retrain</button>
        <button class="btn btn-secondary" id="refresh-button" onclick="refresh()">Refresh</button>
      </div>
    </section>

    <section class="panel section-panel">
      <div class="section-head">
        <div>
          <div class="section-label">Pipeline status</div>
          <h2>Operational checks</h2>
        </div>
      </div>
      <div class="status-table">
        <div class="status-row"><span>System state</span><strong id="pipeline-state">Waiting for status</strong></div>
        <div class="status-row"><span>Rows extracted</span><strong id="status-extracted">-</strong></div>
        <div class="status-row"><span>Rows cleaned</span><strong id="status-cleaned">-</strong></div>
        <div class="status-row"><span>Predictions written</span><strong id="status-predicted">-</strong></div>
        <div class="status-row"><span>Elapsed time</span><strong id="status-elapsed">-</strong></div>
      </div>
    </section>

    <section class="panel section-panel">
      <div class="section-head">
        <div>
          <div class="section-label">Map legend</div>
          <h2>Reading the display</h2>
        </div>
      </div>
      <div class="legend">
        <div class="legend-item"><span class="swatch" style="background:#94a3b8"></span> Idle or near-stationary vessel</div>
        <div class="legend-item"><span class="swatch" style="background:#2f855a"></span> Moderate speed over ground</div>
        <div class="legend-item"><span class="swatch" style="background:#d97745"></span> Fast vessel movement</div>
        <div class="legend-item"><span class="track-demo"></span> Predicted trajectory projection</div>
      </div>
    </section>
  </aside>

  <main class="stack">
    <section class="panel map-panel">
      <div class="map-toolbar">
        <div>
          <div class="section-label">Operational view</div>
          <h2>Finland maritime traffic overview</h2>
          <p class="map-subtitle">Markers show the latest AIS position. Dashed routes extend the current prediction horizon when consecutive messages stay fresh.</p>
        </div>
        <div class="capsule-group">
          <span class="capsule" id="last-update">Map refresh pending</span>
          <span class="capsule subtle" id="selection-state">No vessel selected</span>
        </div>
      </div>
      <div id="map"></div>
      <div class="map-footer">
        <span>Live source: Digitraffic Marine Traffic MQTT. Storage and ETL run on local PostgreSQL.</span>
        <span id="status-bar">No ETL run yet.</span>
      </div>
    </section>
  </main>

  <aside class="stack detail-column">
    <section class="panel section-panel detail-panel">
      <div class="section-head">
        <div>
          <div class="section-label">Selected vessel</div>
          <h3>Current record</h3>
        </div>
      </div>
      <div id="detail-empty" class="detail-empty">Select a vessel marker to inspect the latest AIS record, metadata, and forecasted next position.</div>
      <div id="detail-content" class="detail-content hidden">
        <div>
          <h3 id="info-name">Unknown vessel</h3>
          <div class="detail-subtitle" id="info-subtitle">MMSI pending</div>
        </div>
        <div class="detail-pills">
          <span class="detail-pill" id="info-status-pill">Status -</span>
          <span class="detail-pill" id="info-speed-pill">Speed -</span>
          <span class="detail-pill" id="info-direction-pill">Direction -</span>
        </div>
        <div class="detail-grid">
          <div class="detail-row"><span>Current status</span><strong id="info-status">-</strong></div>
          <div class="detail-row"><span>Last update</span><strong id="info-last-update">-</strong></div>
          <div class="detail-row"><span>Movement summary</span><strong id="info-movement">-</strong></div>
          <div class="detail-row"><span>Predicted shift</span><strong id="info-shift">-</strong></div>
          <div class="detail-row"><span>Prediction algorithm</span><strong id="info-model">-</strong></div>
        </div>
        <div class="detail-section-title">Technical details</div>
        <div class="detail-grid">
          <div class="detail-row"><span>MMSI</span><strong id="info-mmsi">-</strong></div>
          <div class="detail-row"><span>Vessel type</span><strong id="info-type">-</strong></div>
          <div class="detail-row"><span>Current position</span><strong id="info-position">-</strong></div>
          <div class="detail-row"><span>Predicted position</span><strong id="info-pred-position">-</strong></div>
          <div class="detail-row"><span>Course / heading</span><strong id="info-heading">-</strong></div>
          <div class="detail-row"><span>Navigation status</span><strong id="info-nav">-</strong></div>
          <div class="detail-row"><span>Message gap</span><strong id="info-gap">-</strong></div>
        </div>
      </div>
    </section>

    <section class="panel section-panel">
      <div class="section-head">
        <div>
          <div class="section-label">Prediction method</div>
          <h3>Deployment rationale</h3>
        </div>
      </div>
      <div class="route-note">
        Constant velocity is the deployed prediction algorithm because it is easy to explain, stable in a live ETL loop, and strong enough for short-horizon vessel projection without the overhead of continuous ML retraining.
      </div>
      <div class="pipeline-strip" style="margin-top:16px">
        <div class="pipeline-step">
          <div class="step-index">1</div>
          <div>
            <strong>Ingest</strong>
            <p>Live MQTT messages are written to PostgreSQL with raw timestamps and vessel metadata preserved.</p>
          </div>
        </div>
        <div class="pipeline-step">
          <div class="step-index">2</div>
          <div>
            <strong>Transform</strong>
            <p>The ETL pipeline cleans message gaps and derives the most recent movement features for each vessel.</p>
          </div>
        </div>
        <div class="pipeline-step">
          <div class="step-index">3</div>
          <div>
            <strong>Predict</strong>
            <p>The dashboard projects the next position forward and renders the result as a dashed route extension.</p>
          </div>
        </div>
      </div>
    </section>
  </aside>
</div>

<script>
const NAV_STATUS_LABELS = {
  0: 'Under way',
  1: 'At anchor',
  2: 'Not under command',
  3: 'Restricted manoeuvrability',
  4: 'Constrained by draught',
  5: 'Moored',
  6: 'Aground',
  7: 'Fishing',
  8: 'Under sail',
  15: 'Undefined'
};

const map = L.map('map', { zoomControl: false, preferCanvas: true }).setView([60.3, 22.6], 7);
L.control.zoom({ position: 'bottomright' }).addTo(map);
L.tileLayer('https://{s}.basemaps.cartocdn.com/rastertiles/voyager/{z}/{x}/{y}{r}.png', {
  attribution: '&copy; OpenStreetMap &copy; CARTO',
  maxZoom: 18
}).addTo(map);

const markers = {};
const arrows = {};
const animationFrames = {};
let selectedMmsi = null;
let hasFitBounds = false;

function speedColor(sog) {
  if (sog == null || sog < 1) return '#94a3b8';
  if (sog < 8) return '#0b7285';
  if (sog < 15) return '#2f855a';
  return '#d97745';
}

function parseUtc(value) {
  if (!value) return null;
  const normalized = value.includes('T') ? value : value.replace(' ', 'T');
  const parsed = new Date(normalized);
  return Number.isNaN(parsed.getTime()) ? null : parsed;
}

function formatNumber(value, digits = 1, suffix = '') {
  if (value == null || Number.isNaN(Number(value))) return '-';
  return `${Number(value).toFixed(digits)}${suffix}`;
}

function formatModelName(name) {
  if (!name) return '-';
  return String(name)
    .split('_')
    .filter(Boolean)
    .map((part) => part.charAt(0).toUpperCase() + part.slice(1))
    .join(' ');
}

function formatTime(value) {
  const parsed = parseUtc(value);
  if (!parsed) return '-';
  return parsed.toLocaleString([], {
    year: 'numeric',
    month: 'short',
    day: '2-digit',
    hour: '2-digit',
    minute: '2-digit',
    second: '2-digit',
    hour12: false,
    timeZone: 'UTC'
  }) + ' UTC';
}

function formatRelativeTime(value) {
  const parsed = parseUtc(value);
  if (!parsed) return '-';

  const deltaSeconds = Math.max(0, Math.round((Date.now() - parsed.getTime()) / 1000));
  if (deltaSeconds < 60) return `${deltaSeconds}s ago`;

  const deltaMinutes = Math.round(deltaSeconds / 60);
  if (deltaMinutes < 60) return `${deltaMinutes} min ago`;

  const deltaHours = Math.round(deltaMinutes / 60);
  if (deltaHours < 24) return `${deltaHours} h ago`;

  const deltaDays = Math.round(deltaHours / 24);
  return `${deltaDays} d ago`;
}

function directionFromBearing(angle) {
  if (angle == null || Number.isNaN(Number(angle))) return '-';
  const normalized = ((Number(angle) % 360) + 360) % 360;
  const directions = ['North', 'Northeast', 'East', 'Southeast', 'South', 'Southwest', 'West', 'Northwest'];
  return directions[Math.round(normalized / 45) % 8];
}

function directionFromDelta(dLat, dLon) {
  if (dLat == null || dLon == null) return '-';
  if (Math.abs(dLat) < 1e-9 && Math.abs(dLon) < 1e-9) return 'Same position';
  const bearing = (Math.atan2(dLon, dLat) * 180 / Math.PI + 360) % 360;
  return directionFromBearing(bearing);
}

function haversineKm(lat1, lon1, lat2, lon2) {
  if ([lat1, lon1, lat2, lon2].some((value) => value == null || Number.isNaN(Number(value)))) {
    return null;
  }

  const toRad = (degrees) => Number(degrees) * Math.PI / 180;
  const earthRadiusKm = 6371;
  const dLat = toRad(Number(lat2) - Number(lat1));
  const dLon = toRad(Number(lon2) - Number(lon1));
  const a =
    Math.sin(dLat / 2) ** 2 +
    Math.cos(toRad(lat1)) * Math.cos(toRad(lat2)) * Math.sin(dLon / 2) ** 2;

  return 2 * earthRadiusKm * Math.atan2(Math.sqrt(a), Math.sqrt(1 - a));
}

function formatDistance(distanceKm) {
  if (distanceKm == null || Number.isNaN(Number(distanceKm))) return '-';
  if (distanceKm < 0.1) return `${Math.round(distanceKm * 1000)} m`;
  if (distanceKm < 10) return `${distanceKm.toFixed(1)} km`;
  return `${distanceKm.toFixed(0)} km`;
}

function navStatusName(value) {
  if (value == null) return 'Unknown';
  return NAV_STATUS_LABELS[value] || String(value);
}

function describeFreshness(vessels) {
  const times = vessels
    .map((v) => parseUtc(v.ais_time))
    .filter(Boolean)
    .sort((a, b) => b.getTime() - a.getTime());

  if (!times.length) {
    return { label: 'No live AIS rows loaded yet.', selection: 'No vessel selected' };
  }

  const newest = times[0];
  const ageSeconds = Math.max(0, Math.round((Date.now() - newest.getTime()) / 1000));
  const freshness = ageSeconds < 90
    ? `Feed freshness ${ageSeconds}s`
    : ageSeconds < 300
      ? `Feed freshness ${Math.round(ageSeconds / 60)} min`
      : `Feed freshness ${Math.round(ageSeconds / 60)} min (stale)`;

  return {
    label: freshness,
    selection: `Latest AIS ${newest.toLocaleTimeString([], { hour: '2-digit', minute: '2-digit', second: '2-digit' })}`
  };
}

function makeIcon(sog, heading) {
  const color = speedColor(sog);
  const rotation = heading != null && heading >= 0 && heading <= 360 ? heading : 0;
  const svg = `
    <svg xmlns="http://www.w3.org/2000/svg" width="34" height="40" viewBox="0 0 34 40">
      <g transform="translate(17,20) rotate(${rotation}) translate(-17,-20)">
        <ellipse cx="17" cy="31.4" rx="8.8" ry="4.2" fill="rgba(16,39,54,0.18)" />
        <path d="M17 3 L26 19.5 L21.2 30.5 L17 36 L12.8 30.5 L8 19.5 Z" fill="${color}" stroke="#123246" stroke-width="2.4" />
        <path d="M17 9.4 L20.2 16.1 L17 14.3 L13.8 16.1 Z" fill="#f8fafc" />
      </g>
    </svg>
  `;
  return L.divIcon({
    html: svg,
    className: '',
    iconSize: [34, 40],
    iconAnchor: [17, 32]
  });
}

function navStatusLabel(value) {
  if (value == null) return '-';
  return NAV_STATUS_LABELS[value] ? `${NAV_STATUS_LABELS[value]} (${value})` : String(value);
}

function updateStatus(status) {
  const state = status.error ? `Error: ${status.error}` : (status.status || 'No run yet');
  document.getElementById('pipeline-state').textContent = state;
  document.getElementById('status-extracted').textContent = status.extracted ?? '-';
  document.getElementById('status-cleaned').textContent = status.cleaned ?? '-';
  document.getElementById('status-predicted').textContent = status.predicted ?? '-';
  document.getElementById('status-elapsed').textContent =
    status.elapsed_sec != null ? `${Number(status.elapsed_sec).toFixed(2)} s` : '-';
  document.getElementById('etl-summary').textContent =
    status.predicted != null ? `${status.predicted} rows` : state;
  document.getElementById('etl-duration').textContent =
    status.elapsed_sec != null ? `Completed in ${Number(status.elapsed_sec).toFixed(2)} seconds.` : 'Scheduled or manual execution status.';
}

function showInfo(vessel) {
  selectedMmsi = String(vessel.mmsi);
  document.getElementById('detail-empty').classList.add('hidden');
  document.getElementById('detail-content').classList.remove('hidden');

  const dLat = vessel.pred_next_latitude != null && vessel.latitude != null
    ? Number(vessel.pred_next_latitude) - Number(vessel.latitude)
    : null;
  const dLon = vessel.pred_next_longitude != null && vessel.longitude != null
    ? Number(vessel.pred_next_longitude) - Number(vessel.longitude)
    : null;
  const predictedDistanceKm = haversineKm(
    vessel.latitude,
    vessel.longitude,
    vessel.pred_next_latitude,
    vessel.pred_next_longitude
  );
  const projectedDirection = directionFromDelta(dLat, dLon);
  const travelDirection = directionFromBearing(vessel.cog != null ? vessel.cog : vessel.heading);
  const statusName = navStatusName(vessel.nav_status);
  const speedText = vessel.sog != null ? formatNumber(vessel.sog, 1, ' kn') : 'Unknown speed';
  const movementSummary =
    travelDirection === '-'
      ? `Moving at ${speedText}`
      : `Moving ${travelDirection.toLowerCase()} at ${speedText}`;
  const shiftSummary =
    predictedDistanceKm == null || projectedDirection === '-'
      ? 'No prediction available'
      : `${formatDistance(predictedDistanceKm)} toward ${projectedDirection.toLowerCase()}`;

  document.getElementById('selection-state').textContent = vessel.vessel_name || `MMSI ${vessel.mmsi}`;
  document.getElementById('info-name').textContent = vessel.vessel_name || 'Unnamed vessel';
  document.getElementById('info-subtitle').textContent = `MMSI ${vessel.mmsi}`;
  document.getElementById('info-status-pill').textContent = statusName;
  document.getElementById('info-speed-pill').textContent = speedText;
  document.getElementById('info-direction-pill').textContent =
    projectedDirection !== '-' && projectedDirection !== 'Same position'
      ? `Toward ${projectedDirection}`
      : (travelDirection !== '-' ? travelDirection : 'Direction unknown');
  document.getElementById('info-status').textContent = statusName;
  document.getElementById('info-last-update').textContent =
    vessel.ais_time ? `${formatRelativeTime(vessel.ais_time)} (${formatTime(vessel.ais_time)})` : '-';
  document.getElementById('info-movement').textContent = movementSummary;
  document.getElementById('info-shift').textContent = shiftSummary;
  document.getElementById('info-model').textContent = formatModelName(vessel.model_name);
  document.getElementById('info-mmsi').textContent = vessel.mmsi;
  document.getElementById('info-type').textContent = vessel.vessel_type || '-';
  document.getElementById('info-position').textContent =
    `${formatNumber(vessel.latitude, 5)}, ${formatNumber(vessel.longitude, 5)}`;
  document.getElementById('info-pred-position').textContent =
    `${formatNumber(vessel.pred_next_latitude, 5)}, ${formatNumber(vessel.pred_next_longitude, 5)}`;
  document.getElementById('info-heading').textContent =
    `${formatNumber(vessel.cog, 1, ' deg')} / ${vessel.heading != null ? vessel.heading + ' deg' : '-'}`;
  document.getElementById('info-nav').textContent = navStatusLabel(vessel.nav_status);
  document.getElementById('info-gap').textContent = vessel.delta_time_sec != null ? `${Math.round(vessel.delta_time_sec)} s` : '-';
}

function clearSelectionIfMissing(vessels) {
  if (!selectedMmsi) return;
  const selected = vessels.find((v) => String(v.mmsi) === selectedMmsi);
  if (!selected) {
    selectedMmsi = null;
    document.getElementById('selection-state').textContent = 'No vessel selected';
    document.getElementById('detail-empty').classList.remove('hidden');
    document.getElementById('detail-content').classList.add('hidden');
    return;
  }
  showInfo(selected);
}

function updateSummary(vessels) {
  const predictionCount = vessels.filter(
    (v) => v.pred_next_latitude != null && v.pred_next_longitude != null
  ).length;
  const freshness = describeFreshness(vessels);

  document.getElementById('vessel-count').textContent = String(vessels.length);
  document.getElementById('prediction-count').textContent = String(predictionCount);
  document.getElementById('prediction-note').textContent = predictionCount
    ? 'Forecasts available for active vessels.'
    : 'Prediction rows will appear after ETL writes.';
  document.getElementById('freshness-chip').textContent = freshness.label;
  document.getElementById('last-update').textContent = `Dashboard refresh ${new Date().toLocaleTimeString([], { hour: '2-digit', minute: '2-digit', second: '2-digit' })}`;

  if (!selectedMmsi) {
    document.getElementById('selection-state').textContent = freshness.selection;
  }

  if (vessels.length > 0 && vessels[0].model_name) {
    const algorithmName = formatModelName(vessels[0].model_name);
    document.getElementById('model-badge').textContent = algorithmName;
    document.getElementById('model-note').textContent = `${algorithmName} is the deployed prediction algorithm.`;
  }
}

async function refreshStatus() {
  const response = await fetch('/api/status');
  const status = await response.json();
  updateStatus(status);
}

function markerPopup(vessel) {
  return `<strong>${vessel.vessel_name || 'Unnamed vessel'}</strong><br>MMSI ${vessel.mmsi}<br>Algorithm ${formatModelName(vessel.model_name)}<br>SOG ${formatNumber(vessel.sog, 1, ' kn')}`;
}

async function refresh() {
  const refreshButton = document.getElementById('refresh-button');
  refreshButton.disabled = true;
  try {
    const [vesselResponse, statusResponse] = await Promise.all([
      fetch('/api/vessels'),
      fetch('/api/status')
    ]);

    const vesselPayload = await vesselResponse.json();
    const statusPayload = await statusResponse.json();
    const vessels = vesselPayload.vessels || [];
    const seen = new Set();
    const bounds = [];

    updateSummary(vessels);
    updateStatus(statusPayload);
    document.getElementById('status-bar').textContent = 'Dashboard synced with API endpoints.';

    for (const vessel of vessels) {
      const key = String(vessel.mmsi);
      seen.add(key);

      const lat = Number(vessel.latitude);
      const lon = Number(vessel.longitude);
      if (Number.isNaN(lat) || Number.isNaN(lon)) continue;
      bounds.push([lat, lon]);

      const targetLat = vessel.pred_next_latitude != null ? Number(vessel.pred_next_latitude) : lat;
      const targetLon = vessel.pred_next_longitude != null ? Number(vessel.pred_next_longitude) : lon;

      if (!markers[key]) {
        markers[key] = L.marker([lat, lon], { icon: makeIcon(vessel.sog, vessel.heading) }).addTo(map);
      } else {
        markers[key].setLatLng([lat, lon]);
        markers[key].setIcon(makeIcon(vessel.sog, vessel.heading));
      }

      markers[key]
        .bindPopup(markerPopup(vessel))
        .off('click')
        .on('click', () => showInfo(vessel));

      animateMarker(markers[key], lat, lon, targetLat, targetLon, 30000);

      const horizonSteps = 30;
      const maxGapSeconds = 60;
      if (
        vessel.pred_next_latitude != null &&
        vessel.pred_next_longitude != null &&
        (vessel.delta_time_sec == null || vessel.delta_time_sec <= maxGapSeconds)
      ) {
        const dLat = Number(vessel.pred_next_latitude) - Number(vessel.latitude);
        const dLon = Number(vessel.pred_next_longitude) - Number(vessel.longitude);
        const projectedLat = lat + dLat * horizonSteps;
        const projectedLon = lon + dLon * horizonSteps;

        if (!Number.isNaN(projectedLat) && !Number.isNaN(projectedLon)) {
          if (arrows[key]) map.removeLayer(arrows[key]);
          arrows[key] = L.polyline([[lat, lon], [projectedLat, projectedLon]], {
            color: '#d97745',
            weight: 3,
            opacity: 0.92,
            dashArray: '7 6'
          }).addTo(map);
        }
      } else if (arrows[key]) {
        map.removeLayer(arrows[key]);
        delete arrows[key];
      }
    }

    for (const key of Object.keys(markers)) {
      if (!seen.has(key)) {
        map.removeLayer(markers[key]);
        delete markers[key];
        if (arrows[key]) {
          map.removeLayer(arrows[key]);
          delete arrows[key];
        }
      }
    }

    clearSelectionIfMissing(vessels);

    if (!hasFitBounds && bounds.length > 3) {
      map.fitBounds(bounds, { padding: [28, 28] });
      hasFitBounds = true;
    }
  } catch (error) {
    document.getElementById('status-bar').textContent = `Dashboard refresh failed: ${error}`;
  } finally {
    refreshButton.disabled = false;
  }
}

async function runEtl() {
  const button = document.getElementById('etl-button');
  button.disabled = true;
  document.getElementById('status-bar').textContent = 'Running ETL cycle...';
  try {
    const response = await fetch('/api/run', { method: 'POST' });
    const data = await response.json();
    updateStatus(data);
    document.getElementById('status-bar').textContent =
      data.predicted != null
        ? `ETL completed: ${data.predicted} predictions written in ${Number(data.elapsed_sec || 0).toFixed(2)} s.`
        : (data.status || 'ETL request finished.');
    await refresh();
  } catch (error) {
    document.getElementById('status-bar').textContent = `ETL error: ${error}`;
  } finally {
    button.disabled = false;
  }
}

async function triggerTrain() {
  const button = document.getElementById('train-button');
  button.disabled = true;
  try {
    const response = await fetch('/api/train', { method: 'POST' });
    const data = await response.json();
    document.getElementById('status-bar').textContent = data.status || 'Training request finished.';
  } catch (error) {
    document.getElementById('status-bar').textContent = `Training error: ${error}`;
  } finally {
    button.disabled = false;
  }
}

function animateMarker(marker, fromLat, fromLon, toLat, toLon, duration) {
  const key = marker._leaflet_id;
  if (animationFrames[key]) cancelAnimationFrame(animationFrames[key]);

  const start = performance.now();

  function step(now) {
    const t = Math.min((now - start) / duration, 1);
    const eased = t < 0.5 ? 2 * t * t : -1 + (4 - 2 * t) * t;
    const currentLat = fromLat + (toLat - fromLat) * eased;
    const currentLon = fromLon + (toLon - fromLon) * eased;
    marker.setLatLng([currentLat, currentLon]);
    if (t < 1) animationFrames[key] = requestAnimationFrame(step);
  }

  animationFrames[key] = requestAnimationFrame(step);
}

refresh();
setInterval(refresh, 30000);
</script>
</body>
</html>"""


@app.get("/", response_class=HTMLResponse)
def dashboard():
    return HTMLResponse(DASHBOARD_HTML)
