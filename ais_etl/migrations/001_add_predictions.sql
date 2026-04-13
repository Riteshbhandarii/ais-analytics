-- Migration: add ais_predictions table
-- Run once against your existing postgres database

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
