# AIS Analytics

AIS Analytics is a data engineering project that ingests live Automatic Identification System (AIS) vessel data from Digitraffic, stores it in PostgreSQL, transforms it through an ETL pipeline, predicts short-horizon vessel movement, and serves the results through a FastAPI API and a live map dashboard.

The deployed prediction method is `constant_velocity`. It was selected because it is fast, explainable, stable in a live pipeline, and easier to defend for this project than a heavier retraining-based ML setup.

## Final System

The current application flow is:

1. Digitraffic Marine Traffic MQTT feed publishes live vessel messages.
2. The ingestor writes raw AIS messages and vessel metadata into PostgreSQL.
3. The ETL loop extracts recent rows, cleans message gaps, builds motion features, and generates predictions.
4. Predictions are stored in `ais_predictions`.
5. FastAPI exposes the latest vessel state and ETL status.
6. The dashboard visualizes current vessel positions and projected trajectories on a live map.

## Course Requirement Coverage

This repository now covers the core project requirements:

- `Data ingestion`: live AIS collection from an external public source
- `Data storage`: PostgreSQL schema for vessels, AIS messages, and predictions
- `ETL / processing`: repeatable transformation pipeline over recent live data
- `Prediction`: deployed constant-velocity trajectory prediction and documented XGBoost comparison work
- `API access`: FastAPI endpoints for vessel data and ETL status
- `Visualization`: web dashboard showing vessels and predicted movement
- `Documentation`: README, SQL schema, notebooks, and project documentation under `docs/`

## Repository Structure

- `ais_etl/`: main live application, API, dashboard, ETL pipeline, and prediction logic
- `sql/`: PostgreSQL schema and migration scripts
- `notebooks/`: analysis and model-comparison notebooks
- `src/ais_analytics/`: earlier ingestion-focused package kept as historical project code
- `docs/`: project documentation and architecture material
- `requirements.txt`: root dependency entrypoint for the application and notebooks

## Data Model

Main database tables:

- `vessels`: vessel metadata keyed by `mmsi`
- `ais_messages`: raw vessel movement messages with timestamps and navigation data
- `ais_predictions`: ETL output linked back to the source AIS message by `ais_message_id`

The schema is defined in `sql/schema.sql`, and ETL-specific prediction storage is hardened by the migration in `ais_etl/migrations/001_add_predictions.sql`.

## Prediction Approach

### Deployed model

`constant_velocity` is the default active model in the live pipeline.

Why it was selected:

- it projects vessel motion forward instead of just repeating the latest position
- it is simple to explain during the presentation
- it is cheap to run every ETL cycle
- it avoids the operational complexity of scheduled ML retraining for the final project build

### Experimental comparison model

`xgboost` remains in the repository as an evaluated comparison approach, not as the default production path.

Why it was not chosen as the deployed model:

- it did not show a strong enough practical advantage over constant velocity
- it adds artifact management and retraining complexity
- it is harder to justify for a live course project where reliability and clarity matter more than model sophistication alone

The supporting comparison work is documented in `notebooks/ais_prediction_prep.ipynb`.

## Environment Requirements

- Python `3.12` or compatible Python `3.x`
- PostgreSQL running locally on `localhost:5432`
- database name `postgres`
- database user `postgres`
- internet access for live MQTT ingestion from Digitraffic

Environment variables are loaded from `.env` when available.

Example:

```env
AIS_DB_PASSWORD=your_database_password
ETL_ACTIVE_MODEL=constant_velocity
ETL_ENABLE_TRAINING=0
ETL_ENABLE_INGESTOR=1
```

## Setup

1. Create and activate a virtual environment.
2. Install dependencies.
3. Start PostgreSQL.
4. Apply the schema.

Example setup:

```bash
python3 -m venv .venv
source .venv/bin/activate
python3 -m pip install -r requirements.txt
psql -U postgres -d postgres -f sql/schema.sql
```

## Run The Live Application

From the repository root:

```bash
source .venv/bin/activate
export ETL_ACTIVE_MODEL=constant_velocity
export ETL_ENABLE_TRAINING=0
export ETL_ENABLE_INGESTOR=1
python3 -m ais_etl
```

Open:

```text
http://127.0.0.1:8000/
```

This starts:

- the MQTT ingestor
- the ETL loop
- the FastAPI server
- the Leaflet dashboard

## Useful Run Modes

### Live mode

Use the default settings above to ingest fresh AIS data and predict on live traffic.

### Dashboard or API smoke-test mode

If you want to start the server without live ingestion:

```bash
ETL_ENABLE_INGESTOR=0 ETL_ENABLE_TRAINING=0 python3 -m ais_etl
```

This is useful when the database already contains AIS rows and you want to test the API or dashboard without waiting for new MQTT traffic.

## API Endpoints

- `GET /api/vessels`: latest vessel position plus prediction per vessel
- `GET /api/status`: most recent ETL run summary
- `POST /api/run`: manually trigger one ETL cycle
- `POST /api/train`: optional XGBoost retraining trigger when training is enabled
- `GET /`: dashboard UI

## What The Dashboard Shows

- live vessel markers colored by speed
- predicted route overlays for fresh vessel tracks
- ETL status metrics
- deployed model badge
- selected vessel details including latest AIS values and predicted next position

## Notes

- Raw AIS messages are preserved in the database for traceability.
- The live presentation build is designed around `constant_velocity`.
- XGBoost support is kept for comparison work, not as the default demo path.
- The project does not process personal data; it works with public maritime traffic data.
