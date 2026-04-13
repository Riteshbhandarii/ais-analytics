"""
main.py — starts everything:
  1. Ingestor (background thread) — MQTT → PostgreSQL (vessels + ais_messages)
  2. ETL loop (background thread)  — clean + feature eng + predict every 30s
  3. Trainer scheduler (background thread) — retrains XGBoost every 6h
  4. FastAPI/Uvicorn server (foreground)

The ingestor MUST be running for the ETL to have data.
If the DB is unreachable at startup, the process exits immediately.
"""
from __future__ import annotations

import asyncio
import logging
import os
import sys
import threading
import time
import uuid

import certifi
import paho.mqtt.client as mqtt
import psycopg2

from ais_etl.etl.config import DB_CONFIG, ETL_CONFIG
from ais_etl.etl.pipeline import run_loop
from ais_etl.etl.trainer import TRAINING_LOCK, train as run_train
from ais_etl.server import app, registry, set_last_status

try:
    import ingestor as _ingestor_mod
    _INGESTOR_AS_PACKAGE = True
except ImportError:
    _INGESTOR_AS_PACKAGE = False

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
)
logger = logging.getLogger("main")

def _run_ingestor_inline() -> None:
    """
    Self-contained MQTT ingestor that mirrors ingestor.py exactly.
    Runs its own asyncio event loop inside this thread.
    """
    import json
    from datetime import datetime, timezone

    conn = psycopg2.connect(**DB_CONFIG)
    cur  = conn.cursor()
    loop = asyncio.new_event_loop()
    asyncio.set_event_loop(loop)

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

    async def _ensure_vessel(mmsi):
        await asyncio.to_thread(cur.execute,
            "INSERT INTO vessels (mmsi) VALUES (%s) ON CONFLICT (mmsi) DO NOTHING", (mmsi,))
        await asyncio.to_thread(conn.commit)

    async def _save_vessel(mmsi, data):
        await asyncio.to_thread(cur.execute, """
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
        await asyncio.to_thread(conn.commit)

    async def _save_ais(mmsi, data):
        t  = datetime.fromtimestamp(data["time"], tz=timezone.utc)
        la = _opt_float(data.get("lat"), lo=-90,  hi=90)
        lo = _opt_float(data.get("lon"), lo=-180, hi=180)
        if la is None or lo is None: return
        await asyncio.to_thread(cur.execute, """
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
        await asyncio.to_thread(conn.commit)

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

    def on_connect(client, userdata, flags, reason_code, properties):
        logger.info("Ingestor connected to Digitraffic MQTT")
        client.subscribe("vessels-v2/+/location")
        client.subscribe("vessels-v2/+/metadata")
        logger.info("Ingestor subscribed to location + metadata topics")

    def on_message(client, userdata, msg):
        try:
            data = json.loads(msg.payload.decode("utf-8"))
            if msg.topic.endswith("/location"):
                asyncio.run_coroutine_threadsafe(_proc_location(msg.topic, data), loop)
            elif msg.topic.endswith("/metadata"):
                asyncio.run_coroutine_threadsafe(_proc_meta(msg.topic, data), loop)
        except Exception as exc:
            logger.debug("Ingestor message error: %s", exc)

    client = mqtt.Client(
        client_id=f"ais-{uuid.uuid4()}",
        transport="websockets",
        protocol=mqtt.MQTTv5,
        callback_api_version=mqtt.CallbackAPIVersion.VERSION2,
    )
    client.tls_set(ca_certs=certifi.where())
    client.on_connect = on_connect
    client.on_message = on_message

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
        conn.close()


def _run_ingestor_package() -> None:
    """Run ingestor via its own async main() (original package path)."""
    loop = asyncio.new_event_loop()
    _ingestor_mod.event_loop = loop
    asyncio.set_event_loop(loop)
    loop.run_until_complete(_ingestor_mod.main())


def _start_ingestor() -> threading.Thread:
    if not ETL_CONFIG["ingestor_enabled"]:
        logger.info("Ingestor disabled by configuration.")
        return None

    if _INGESTOR_AS_PACKAGE:
        target = _run_ingestor_package
        logger.info("Ingestor: using package import.")
    else:
        target = _run_ingestor_inline
        logger.info("Ingestor: using inline implementation.")

    t = threading.Thread(target=target, name="ingestor", daemon=True)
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

def main() -> None:
    import uvicorn

    # Verify DB is reachable before starting anything 
    logger.info("Checking database connection...")
    try:
        _chk = psycopg2.connect(**DB_CONFIG)
        _chk.close()
        logger.info("Database OK.")
    except psycopg2.OperationalError as exc:
        logger.critical("Cannot connect to database: %s — aborting.", exc)
        sys.exit(1)

    # Ingestor (MQTT → DB) 
    _start_ingestor()

    # ETL loop 
    threading.Thread(target=_etl_thread, name="etl-loop", daemon=True).start()
    logger.info("ETL loop started (interval=%ds).", ETL_CONFIG["interval_seconds"])

    # Trainer scheduler 
    if ETL_CONFIG["enable_training"]:
        threading.Thread(target=_trainer_thread, name="trainer", daemon=True).start()
        logger.info("Trainer scheduler started (every %dh).", ETL_CONFIG["retrain_interval_hours"])
    else:
        logger.info("Trainer scheduler disabled. Active model: %s", ETL_CONFIG["active_model"])

    # Web server
    host = os.getenv("HOST", "0.0.0.0")
    port = int(os.getenv("PORT", "8000"))
    logger.info("Web server starting on %s:%d", host, port)
    uvicorn.run(app, host=host, port=port, log_level="warning")


if __name__ == "__main__":
    main()
