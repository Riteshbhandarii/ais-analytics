"""
Model registry — wraps constant-velocity rule and XGBoost.
Supports hot-reload: trainer writes a new model; registry picks it up.
"""
from __future__ import annotations

import logging
import pickle
import threading
from abc import ABC, abstractmethod
from pathlib import Path
from typing import Optional

import numpy as np
import pandas as pd

from .config import ETL_CONFIG

logger = logging.getLogger(__name__)

MODELS_DIR = Path(__file__).parent.parent / "models"
MODELS_DIR.mkdir(exist_ok=True)
XGB_MODEL_PATH = MODELS_DIR / "xgboost.pkl"
MODEL_FILE_LOCK = threading.RLock()

class BaseModel(ABC):
    name: str

    @abstractmethod
    def predict(self, df: pd.DataFrame) -> pd.DataFrame:
        """Return DataFrame with pred_next_latitude, pred_next_longitude."""

class ConstantVelocityModel(BaseModel):
    name = "constant_velocity"

    def predict(self, df: pd.DataFrame) -> pd.DataFrame:
        result = pd.DataFrame(index=df.index)
        result["pred_next_latitude"]  = df["latitude"]  + df["delta_latitude"].fillna(0)
        result["pred_next_longitude"] = df["longitude"] + df["delta_longitude"].fillna(0)
        return result

NUMERIC_FEATURES = [
    "latitude", "longitude", "sog", "cog",
    "delta_time_sec", "delta_latitude", "delta_longitude",
    "delta_sog", "delta_latitude_lag2", "delta_longitude_lag2",
    "course_change_deg", "acceleration_sog",
    "time_distance_proxy", "rolling_std_sog_3", "rolling_std_cog_3",
]

class XGBoostModel(BaseModel):
    name = "xgboost"

    def __init__(self, artifact: dict):
        self._lat_model  = artifact["lat_model"]
        self._lon_model  = artifact["lon_model"]
        self._feature_cols = artifact["feature_cols"]
        self._medians    = artifact["medians"]

    def _encode(self, df: pd.DataFrame) -> "xgb.DMatrix":  # type: ignore[name-defined]
        import xgboost as xgb
        numeric = df[self._feature_cols].fillna(self._medians).astype("float32")
        return xgb.DMatrix(numeric, feature_names=self._feature_cols)

    def predict(self, df: pd.DataFrame) -> pd.DataFrame:
        dmat = self._encode(df)
        vel_lat = df["delta_latitude"].fillna(0).to_numpy(dtype=np.float32)
        vel_lon = df["delta_longitude"].fillna(0).to_numpy(dtype=np.float32)

        n_lat = int(self._lat_model.best_iteration) + 1
        n_lon = int(self._lon_model.best_iteration) + 1

        pred_lat = vel_lat + self._lat_model.predict(dmat, iteration_range=(0, n_lat))
        pred_lon = vel_lon + self._lon_model.predict(dmat, iteration_range=(0, n_lon))

        result = pd.DataFrame(index=df.index)
        result["pred_next_latitude"]  = df["latitude"].to_numpy() + pred_lat
        result["pred_next_longitude"] = df["longitude"].to_numpy() + pred_lon
        return result

class ModelRegistry:
    _FALLBACK = ConstantVelocityModel()

    def __init__(self, preferred_model: str | None = None):
        self._lock = threading.RLock()
        self._active: BaseModel = self._FALLBACK
        self._preferred_model = (preferred_model or ETL_CONFIG["active_model"]).strip().lower()
        self._xgb_mtime: Optional[float] = None
        if self._preferred_model not in {"constant_velocity", "xgboost"}:
            logger.warning(
                "Unknown ETL_ACTIVE_MODEL '%s'; falling back to constant_velocity.",
                self._preferred_model,
            )
            self._preferred_model = "constant_velocity"

    def get_active_model(self) -> BaseModel:
        self._reload_if_updated()
        with self._lock:
            return self._active

    def set_model(self, model: BaseModel) -> None:
        with self._lock:
            self._active = model
            logger.info("Active model set to '%s'", model.name)

    def _reload_if_updated(self) -> None:
        if self._preferred_model != "xgboost":
            return

        if not XGB_MODEL_PATH.exists():
            with self._lock:
                self._active = self._FALLBACK
            return

        mtime = XGB_MODEL_PATH.stat().st_mtime
        if mtime == self._xgb_mtime:
            return
        try:
            with MODEL_FILE_LOCK:
                with XGB_MODEL_PATH.open("rb") as f:
                    artifact = pickle.load(f)
            model = XGBoostModel(artifact)
            with self._lock:
                self._active = model
                self._xgb_mtime = mtime
            logger.info("XGBoost model reloaded from %s", XGB_MODEL_PATH)
        except Exception as exc:
            logger.error("Failed to reload XGBoost model: %s", exc)
