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
<title>AIS Live Dashboard</title>
<link rel="stylesheet" href="https://unpkg.com/leaflet@1.9.4/dist/leaflet.css"/>
<script src="https://unpkg.com/leaflet@1.9.4/dist/leaflet.js"></script>
<style>
  * { box-sizing: border-box; margin: 0; padding: 0; }
  body { font-family: 'Segoe UI', sans-serif; background: #0f172a; color: #e2e8f0; display: flex; flex-direction: column; height: 100vh; }
  header { background: #1e293b; padding: 10px 20px; display: flex; align-items: center; gap: 16px; border-bottom: 1px solid #334155; }
  header h1 { font-size: 1.1rem; color: #38bdf8; }
  .badge { font-size: 0.75rem; background: #0ea5e9; color: #fff; padding: 2px 8px; border-radius: 99px; }
  .badge.warn { background: #f59e0b; }
  #status-bar { font-size: 0.75rem; color: #94a3b8; margin-left: auto; }
  #map { flex: 1; }
  .controls { position: fixed; bottom: 20px; right: 20px; display: flex; flex-direction: column; gap: 8px; z-index: 9999; }
  .btn { background: #1e293b; border: 1px solid #334155; color: #e2e8f0; padding: 8px 14px; border-radius: 8px; cursor: pointer; font-size: 0.8rem; }
  .btn:hover { background: #334155; }
  .btn.primary { background: #0ea5e9; border-color: #0ea5e9; color: #fff; }
  .info-panel { position: fixed; top: 60px; right: 12px; width: 260px; background: #1e293b; border: 1px solid #334155; border-radius: 10px; padding: 12px; z-index: 9999; font-size: 0.8rem; }
  .info-panel h3 { color: #38bdf8; margin-bottom: 8px; font-size: 0.9rem; }
  .info-row { display: flex; justify-content: space-between; padding: 3px 0; border-bottom: 1px solid #1e293b; }
  .info-row span:last-child { color: #94a3b8; }
</style>
</head>
<body>
<header>
  <h1>⚓ AIS Live Dashboard</h1>
  <span class="badge" id="vessel-count">— vessels</span>
  <span class="badge warn" id="model-badge">model: —</span>
  <span id="status-bar">Last update: —</span>
</header>

<div id="map"></div>

<div class="info-panel" id="info-panel" style="display:none">
  <h3 id="info-name">Vessel</h3>
  <div class="info-row"><span>MMSI</span><span id="info-mmsi">—</span></div>
  <div class="info-row"><span>Type</span><span id="info-type">—</span></div>
  <div class="info-row"><span>Speed</span><span id="info-sog">—</span></div>
  <div class="info-row"><span>Heading</span><span id="info-heading">—</span></div>
  <div class="info-row"><span>Nav status</span><span id="info-nav">—</span></div>
  <div class="info-row"><span>Time</span><span id="info-time">—</span></div>
  <div class="info-row"><span>Pred Δlat</span><span id="info-dlat">—</span></div>
  <div class="info-row"><span>Pred Δlon</span><span id="info-dlon">—</span></div>
</div>

<div class="controls">
  <button class="btn primary" onclick="runEtl()">▶ Run ETL</button>
  <button class="btn" onclick="triggerTrain()">🔁 Retrain</button>
  <button class="btn" onclick="refresh()">↻ Refresh</button>
</div>

<script>
const map = L.map('map').setView([60, 22], 7);
L.tileLayer('https://{s}.basemaps.cartocdn.com/dark_all/{z}/{x}/{y}{r}.png', {
  attribution: '©OpenStreetMap ©CartoDB', maxZoom: 18
}).addTo(map);

const markers  = {};
const arrows   = {};
let   vesselCount = 0;

function speedColor(sog) {
  if (!sog || sog < 1) return '#64748b';
  if (sog < 8)  return '#2e86ab';
  if (sog < 15) return '#2ecc71';
  return '#f1c40f';
}

function makeIcon(sog, heading) {
  const col = speedColor(sog);
  const rot = (heading && heading >= 0 && heading <= 360) ? heading : 0;
  const svg = `<svg xmlns='http://www.w3.org/2000/svg' width='32' height='32' viewBox='0 0 64 64'>
    <g transform='rotate(${rot},32,32)'>
      <path d='M32 4 L44 22 L44 44 L32 60 L20 44 L20 22 Z' fill='${col}' stroke='#0f172a' stroke-width='3'/>
      <path d='M32 14 L38 24 L32 22 L26 24 Z' fill='#fff' opacity='0.9'/>
    </g>
  </svg>`;
  return L.divIcon({
    html: svg, className: '', iconSize: [32, 32], iconAnchor: [16, 32]
  });
}

function showInfo(v) {
  document.getElementById('info-panel').style.display = '';
  document.getElementById('info-name').textContent = v.vessel_name || 'Unknown';
  document.getElementById('info-mmsi').textContent = v.mmsi;
  document.getElementById('info-type').textContent = v.vessel_type || '—';
  document.getElementById('info-sog').textContent  = v.sog != null ? v.sog.toFixed(1)+' kn' : '—';
  document.getElementById('info-heading').textContent = v.heading != null ? v.heading+'°' : '—';
  document.getElementById('info-nav').textContent  = v.nav_status != null ? v.nav_status : '—';
  document.getElementById('info-time').textContent = v.ais_time ? v.ais_time.slice(0,19)+' UTC' : '—';
  const dlat = v.pred_next_latitude  != null ? (v.pred_next_latitude  - v.latitude).toFixed(5)  : '—';
  const dlon = v.pred_next_longitude != null ? (v.pred_next_longitude - v.longitude).toFixed(5) : '—';
  document.getElementById('info-dlat').textContent = dlat;
  document.getElementById('info-dlon').textContent = dlon;
}

async function refresh() {
  const resp = await fetch('/api/vessels');
  const data = await resp.json();
  const vessels = data.vessels || [];

  vesselCount = vessels.length;
  document.getElementById('vessel-count').textContent = vesselCount + ' vessels';
  document.getElementById('status-bar').textContent = 'Last update: ' + new Date().toLocaleTimeString();

  if (vessels.length > 0 && vessels[0].model_name) {
    document.getElementById('model-badge').textContent = 'model: ' + vessels[0].model_name;
  }

  const seen = new Set();

  for (const v of vessels) {
    const key = String(v.mmsi);
    seen.add(key);
    const lat = parseFloat(v.latitude);
    const lon = parseFloat(v.longitude);
    if (isNaN(lat) || isNaN(lon)) continue;

    // Marker
    const targetLat = v.pred_next_latitude != null ? v.pred_next_latitude : lat;
    const targetLon = v.pred_next_longitude != null ? v.pred_next_longitude : lon;

    if (!markers[key]) {
      markers[key] = L.marker([lat, lon], { icon: makeIcon(v.sog, v.heading) })
        .addTo(map)
        .on('click', () => showInfo(v));
    } else {
      markers[key].setLatLng([lat, lon]);
      markers[key].setIcon(makeIcon(v.sog, v.heading));
      markers[key].off('click').on('click', () => showInfo(v));
    }
    animateMarker(markers[key], lat, lon, targetLat, targetLon, 30_000);

    // Prediction arrow
    const HORIZON_STEPS = 30;
    const MAX_GAP_SEC = 60;
    if (
      v.pred_next_latitude != null && v.pred_next_longitude != null &&
      (v.delta_time_sec == null || v.delta_time_sec <= MAX_GAP_SEC)
    ) {
      const dLat = v.pred_next_latitude - v.latitude;
      const dLon = v.pred_next_longitude - v.longitude;
      const pLat = lat + dLat * HORIZON_STEPS;
      const pLon = lon + dLon * HORIZON_STEPS;
      if (!isNaN(pLat) && !isNaN(pLon)) {
        if (arrows[key]) map.removeLayer(arrows[key]);
        arrows[key] = L.polyline([[lat, lon], [pLat, pLon]], {
          color: '#f97316', weight: 3, opacity: 0.9,
          dashArray: '4 4'
        }).addTo(map);
      }
    }
  }

  // Remove stale markers
  for (const key of Object.keys(markers)) {
    if (!seen.has(key)) {
      map.removeLayer(markers[key]); delete markers[key];
      if (arrows[key]) { map.removeLayer(arrows[key]); delete arrows[key]; }
    }
  }
}

async function runEtl() {
  document.getElementById('status-bar').textContent = 'Running ETL…';
  try {
    const r = await fetch('/api/run', { method: 'POST' });
    const d = await r.json();
    document.getElementById('status-bar').textContent =
      `ETL done: ${d.predicted} preds in ${d.elapsed_sec}s`;
    await refresh();
  } catch(e) {
    document.getElementById('status-bar').textContent = 'ETL error: ' + e;
  }
}

async function triggerTrain() {
  const response = await fetch('/api/train', { method: 'POST' });
  const data = await response.json();
  document.getElementById('status-bar').textContent = data.status || 'Training request finished';
}

const animationFrames = {};

function animateMarker(marker, fromLat, fromLon, toLat, toLon, duration) {
  const key = marker._leaflet_id;
  if (animationFrames[key]) cancelAnimationFrame(animationFrames[key]);

  const start = performance.now();

  function step(now) {
    const t = Math.min((now - start) / duration, 1);
    const easedT = t < 0.5 ? 2*t*t : -1+(4-2*t)*t; // ease in-out
    const curLat = fromLat + (toLat - fromLat) * easedT;
    const curLon = fromLon + (toLon - fromLon) * easedT;
    marker.setLatLng([curLat, curLon]);
    if (t < 1) animationFrames[key] = requestAnimationFrame(step);
  }

  animationFrames[key] = requestAnimationFrame(step);
}

// Auto-refresh every 30s
refresh();
setInterval(refresh, 30_000);
</script>
</body>
</html>"""


@app.get("/", response_class=HTMLResponse)
def dashboard():
    return HTMLResponse(DASHBOARD_HTML)
