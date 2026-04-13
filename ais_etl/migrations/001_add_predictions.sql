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
    created_at          TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

ALTER TABLE ais_predictions
    ADD COLUMN IF NOT EXISTS ais_message_id BIGINT REFERENCES ais_messages(id);

ALTER TABLE ais_predictions
    DROP CONSTRAINT IF EXISTS ais_predictions_mmsi_ais_time_key;

DO $$
BEGIN
    IF NOT EXISTS (
        SELECT 1
        FROM pg_constraint
        WHERE conname = 'ais_predictions_ais_message_id_key'
    ) THEN
        ALTER TABLE ais_predictions
            ADD CONSTRAINT ais_predictions_ais_message_id_key UNIQUE (ais_message_id);
    END IF;
END $$;

CREATE INDEX IF NOT EXISTS idx_ais_pred_mmsi ON ais_predictions(mmsi);
CREATE INDEX IF NOT EXISTS idx_ais_pred_time ON ais_predictions(ais_time DESC);
