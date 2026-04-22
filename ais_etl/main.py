"""
main.py — starts everything:
  1. Ingestor (background thread) — MQTT → PostgreSQL (vessels + ais_messages)
  2. ETL loop (background thread)  — clean + feature eng + predict every 30s
  3. Trainer scheduler (optional background thread) — retrains XGBoost every 6h
  4. FastAPI/Uvicorn server (foreground)

The ingestor MUST be running for the ETL to have data.
If the DB is unreachable at startup, the process exits immediately.
"""
from __future__ import annotations

import asyncio
import logging
import os
import threading
import time
import uuid
import webbrowser
from typing import Any

import certifi
import paho.mqtt.client as mqtt
import psycopg2
from psycopg2 import InterfaceError, OperationalError
import uvicorn

from ais_etl.etl.config import DB_CONFIG, ETL_CONFIG
from ais_etl.etl.pipeline import ensure_schema, run_loop
from ais_etl.etl.trainer import TRAINING_LOCK, train as run_train
from ais_etl.server import app, registry, set_last_status

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
)
logger = logging.getLogger(__name__)


def _run_ingestor():
    """
    Self-contained MQTT ingestor.
    It keeps a single DB connection, but serializes writes behind a lock.
    """
    import json
    from datetime import datetime, timezone

    conn = psycopg2.connect(**DB_CONFIG)
    ensure_schema(conn)
    loop = asyncio.new_event_loop()
    asyncio.set_event_loop(loop)
    db_lock = threading.Lock()

    def _reconnect_db():
        nonlocal conn
        try:
            conn.close()
        except Exception:
            pass
        conn = psycopg2.connect(**DB_CONFIG)
        ensure_schema(conn)
        logger.warning("Ingestor reconnected to PostgreSQL.")

    def _execute(query: str, params: tuple):
        with db_lock:
            try:
                with conn.cursor() as cur:
                    cur.execute(query, params)
                conn.commit()
                return
            except (OperationalError, InterfaceError):
                logger.warning("Ingestor database connection dropped. Reconnecting.")
                _reconnect_db()
            except Exception:
                conn.rollback()
                raise

            try:
                with conn.cursor() as cur:
                    cur.execute(query, params)
                conn.commit()
            except Exception:
                conn.rollback()
                raise

    def _opt_float(v, *, lo=None, hi=None):
        if v is None: return None
        try: p = float(v)
        except (TypeError, ValueError): return None
        if lo is not None and p < lo: return None
        if hi is not None and p > hi: return None
        return p

    def _opt_int(v, *, lo=None, hi=None):
        if v is None: return None
        try: p = int(v)
        except (TypeError, ValueError): return None
        if lo is not None and p < lo: return None
        if hi is not None and p > hi: return None
        return p

    def _reason_code_value(reason_code):
        value = getattr(reason_code, "value", reason_code)
        try:
            return int(value)
        except (TypeError, ValueError):
            try:
                return int(str(value))
            except (TypeError, ValueError):
                return None

    async def _ensure_vessel(mmsi):
        await asyncio.to_thread(
            _execute,
            "INSERT INTO vessels (mmsi) VALUES (%s) ON CONFLICT (mmsi) DO NOTHING", (mmsi,))

    async def _save_vessel(mmsi, data):
        await asyncio.to_thread(_execute, """
            INSERT INTO vessels (mmsi, name, imo, callsign, vessel_type)
            VALUES (%s,%s,%s,%s,%s)
            ON CONFLICT (mmsi) DO UPDATE SET
                name=COALESCE(EXCLUDED.name,vessels.name),
                imo=COALESCE(EXCLUDED.imo,vessels.imo),
                callsign=COALESCE(EXCLUDED.callsign,vessels.callsign),
                vessel_type=COALESCE(EXCLUDED.vessel_type,vessels.vessel_type),
                updated_at=NOW()
        """, (mmsi, data.get("name"), _opt_int(data.get("imo"), lo=1),
              data.get("callSign"), data.get("type")))

    async def _save_ais(mmsi, data):
        t  = datetime.fromtimestamp(data["time"], tz=timezone.utc)
        la = _opt_float(data.get("lat"), lo=-90,  hi=90)
        lo = _opt_float(data.get("lon"), lo=-180, hi=180)
        if la is None or lo is None: return
        await asyncio.to_thread(_execute, """
            INSERT INTO ais_messages
                (ais_time,mmsi,latitude,longitude,sog,cog,heading,nav_status,source_topic)
            VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s)
            ON CONFLICT (mmsi,ais_time,latitude,longitude) DO NOTHING
        """, (t, mmsi, la, lo,
              _opt_float(data.get("sog"), lo=0),
              _opt_float(data.get("cog"), lo=0, hi=360),
              _opt_int(data.get("heading"), lo=0, hi=511),
              _opt_int(data.get("navStat"), lo=0, hi=15),
              f"vessels-v2/{mmsi}/location"))

    async def _proc_location(topic, data):
        try: mmsi = int(topic.split("/")[1])
        except Exception: return
        if not all(k in data for k in ("lat","lon","time")): return
        et = _opt_int(data.get("time"), lo=1)
        if et is None: return
        if et > int(datetime.now(tz=timezone.utc).timestamp()) + 300: return
        await _ensure_vessel(mmsi)
        await _save_ais(mmsi, data)

    async def _proc_meta(topic, data):
        try: mmsi = int(topic.split("/")[1])
        except Exception: return
        await _save_vessel(mmsi, data)

    def _track_future(future: asyncio.Future[Any], topic: str):
        def _done(done_future: asyncio.Future[Any]):
            try:
                done_future.result()
            except Exception as exc:
                logger.error("Ingestor processing failed for topic %s: %s", topic, exc, exc_info=True)

        future.add_done_callback(_done)

    def on_connect(client, userdata, flags, reason_code, properties):
        code_value = _reason_code_value(reason_code)
        if code_value not in (0, None):
            logger.error("Ingestor failed to connect to Digitraffic MQTT: reason_code=%s", reason_code)
            return
        logger.info("Ingestor connected to Digitraffic MQTT")
        client.subscribe("vessels-v2/+/location")
        client.subscribe("vessels-v2/+/metadata")
        client.subscribe("vessels-v2/status")
        logger.info("Ingestor subscribed to location + metadata topics")

    def on_disconnect(client, userdata, disconnect_flags, reason_code, properties):
        logger.warning(
            "Ingestor disconnected from Digitraffic MQTT: reason_code=%s",
            reason_code,
        )

    def on_subscribe(client, userdata, mid, reason_code_list, properties):
        logger.info("Ingestor MQTT subscription acknowledged: %s", reason_code_list)

    def on_message(client, userdata, msg):
        try:
            data = json.loads(msg.payload.decode("utf-8"))
            if msg.topic.endswith("/location"):
                future = asyncio.run_coroutine_threadsafe(_proc_location(msg.topic, data), loop)
                _track_future(future, msg.topic)
            elif msg.topic.endswith("/metadata"):
                future = asyncio.run_coroutine_threadsafe(_proc_meta(msg.topic, data), loop)
                _track_future(future, msg.topic)
            elif msg.topic.endswith("/status"):
                logger.info("Digitraffic status topic update: %s", data)
        except Exception as exc:
            logger.error("Ingestor message error on %s: %s", msg.topic, exc, exc_info=True)

    client = mqtt.Client(
        client_id=f"ais-{uuid.uuid4()}",
        transport="websockets",
        protocol=mqtt.MQTTv5,
        callback_api_version=mqtt.CallbackAPIVersion.VERSION2,
    )
    client.tls_set(ca_certs=certifi.where())
    client.reconnect_delay_set(min_delay=1, max_delay=30)
    client.on_connect = on_connect
    client.on_disconnect = on_disconnect
    client.on_message = on_message
    client.on_subscribe = on_subscribe

    logger.info("Ingestor connecting to meri.digitraffic.fi:443 ...")
    client.connect("meri.digitraffic.fi", 443)

    loop_thread = threading.Thread(target=loop.run_forever, daemon=True, name="ingestor-asyncio")
    loop_thread.start()

    try:
        client.loop_forever()        
    except Exception as exc:
        logger.error("Ingestor MQTT loop crashed: %s", exc)
    finally:
        loop.call_soon_threadsafe(loop.stop)
        loop_thread.join(timeout=1)
        conn.close()

def _start_ingestor():
    if not ETL_CONFIG["ingestor_enabled"]:
        logger.info("Ingestor disabled by configuration.")
        return None

    t = threading.Thread(target=_run_ingestor, name="ingestor", daemon=True)
    t.start()
    return t

def _etl_thread():
    time.sleep(5)
    run_loop(registry, status_callback=set_last_status)


def _trainer_thread():
    interval = ETL_CONFIG["retrain_interval_hours"] * 3600
    time.sleep(60)
    while True:
        if TRAINING_LOCK.acquire(blocking=False):
            try:
                run_train()
            except Exception as exc:
                logger.error("Scheduled training failed: %s", exc, exc_info=True)
            finally:
                TRAINING_LOCK.release()
        else:
            logger.info("Skipping scheduled training because another training job is running.")
        time.sleep(interval)


def _env_enabled(name: str, default: bool) -> bool:
    value = os.getenv(name)
    if value is None:
        return default
    return value.strip().lower() in {"1", "true", "yes", "on"}


def _open_dashboard_when_server_is_ready(host: str, port: int) -> None:
    if not _env_enabled("ETL_OPEN_BROWSER", True):
        return

    browser_host = "127.0.0.1" if host in {"0.0.0.0", "::"} else host
    url = f"http://{browser_host}:{port}/"

    def _open():
        time.sleep(2)
        webbrowser.open(url)

    threading.Thread(target=_open, name="browser-open", daemon=True).start()

def main():
    logger.info("Checking database connection...")
    try:
        check_conn = psycopg2.connect(**DB_CONFIG)
        ensure_schema(check_conn)
        check_conn.close()
        logger.info("Database OK.")
    except psycopg2.OperationalError as exc:
        raise SystemExit(f"Cannot connect to database: {exc}") from exc

    _start_ingestor()

    threading.Thread(target=_etl_thread, name="etl-loop", daemon=True).start()
    logger.info("ETL loop started (interval=%ds).", ETL_CONFIG["interval_seconds"])

    if ETL_CONFIG["enable_training"]:
        threading.Thread(target=_trainer_thread, name="trainer", daemon=True).start()
        logger.info("Trainer scheduler started (every %dh).", ETL_CONFIG["retrain_interval_hours"])
    else:
        logger.info("Trainer scheduler disabled. Active model: %s", ETL_CONFIG["active_model"])

    host = os.getenv("HOST", "0.0.0.0")
    port = int(os.getenv("PORT", "8000"))
    logger.info("Web server starting on %s:%d", host, port)
    _open_dashboard_when_server_is_ready(host, port)
    uvicorn.run(app, host=host, port=port, log_level="warning")


if __name__ == "__main__":
    main()
