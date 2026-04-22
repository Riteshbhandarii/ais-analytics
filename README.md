# AIS Analytics

AIS Analytics is a data engineering project that collects live Automatic Identification System (AIS) vessel data from Digitraffic, stores it in PostgreSQL, processes it through an ETL pipeline, predicts short-horizon vessel movement, and serves the results through an API and a live dashboard.

The final deployed prediction approach is `constant velocity`. It was chosen because it is simple, explainable, stable in a live ETL loop, and appropriate for a course project where reliability and clarity matter more than forcing a heavier ML deployment.

## Project Goal

The goal of the project is to build a working end-to-end AIS data system that can:

- ingest live maritime traffic data from an external source
- store raw data in a structured database
- transform recent data into prediction-ready records
- generate near-real-time vessel trajectory projections
- expose the results through an API
- visualize the data on a map dashboard

## Final System Overview

The final application flow is:

1. Digitraffic Marine Traffic MQTT feed publishes live vessel messages.
2. The ingestor writes raw AIS position messages and vessel metadata into PostgreSQL.
3. The ETL loop extracts recent messages, cleans gaps, builds motion features, and runs the prediction algorithm.
4. Predictions are stored in `ais_predictions`.
5. FastAPI exposes the current vessel state and ETL status.
6. A browser dashboard visualizes live vessel positions and projected trajectories.

## Technology Stack

- `Python`: application logic
- `PostgreSQL`: storage layer
- `FastAPI`: API and server
- `Leaflet.js`: map visualization
- `HTML/CSS/JavaScript`: frontend dashboard
- `Pandas / NumPy`: ETL and feature processing
- `Paho MQTT`: live Digitraffic ingestion
- `XGBoost`: experimental comparison model, not the default deployed algorithm

## Architecture

### Data source

- Source: `Digitraffic Marine Traffic MQTT`
- Data type: live AIS vessel position and metadata messages
- Main fields: `MMSI`, timestamps, latitude, longitude, speed, course, heading, navigation status, and vessel metadata

### Ingestion

The ingestor subscribes to live Digitraffic topics and writes raw records into PostgreSQL. Raw data is preserved for traceability instead of being overwritten by processed results.

### Storage

The project stores data in PostgreSQL with separate tables for:

- vessel metadata
- raw AIS messages
- generated predictions

### ETL

The ETL pipeline:

- extracts recent AIS rows from PostgreSQL
- removes unusable or stale records
- computes movement-related features
- applies the selected prediction algorithm
- stores the results back into PostgreSQL

### Serving

The serving layer has two outputs:

- API endpoints for vessel data and ETL status
- dashboard UI for interactive visualization

## Repository Structure

- `ais_etl/`: main application package, ETL, API, dashboard, and prediction logic
- `ais_etl/etl/`: ETL pipeline, config, model registry, trainer
- `sql/`: PostgreSQL schema and migrations
- `notebooks/`: exploratory analysis and model comparison notebooks
- `src/ais_analytics/`: earlier ingestion-focused project code kept as historical reference
- `docs/`: project documentation and supporting material
- `requirements.txt`: root dependency entrypoint

## Database Model

Main database tables:

- `vessels`
  Stores vessel metadata such as `mmsi`, vessel name, IMO, callsign, and vessel type.

- `ais_messages`
  Stores raw AIS messages with timestamp, position, speed over ground, course over ground, heading, navigation status, and source topic.

- `ais_predictions`
  Stores prediction results linked back to the original AIS message through `ais_message_id`.

Schema files:

- `sql/schema.sql`
- `ais_etl/migrations/001_add_predictions.sql`
- `sql/migrations/harden_schema.sql`

## Prediction Approach

### Deployed prediction algorithm

The deployed algorithm is `constant velocity`.

Why it was selected:

- it projects vessel motion forward instead of keeping the vessel fixed
- it is easy to explain in the presentation
- it is cheap to run continuously
- it integrates well into a live ETL pipeline
- it is more practical for this project than introducing a full retraining-heavy ML deployment

### Experimental comparison algorithm

`XGBoost` was tested as a comparison approach and remains in the repository for experimentation.

Why it was not chosen as the deployed algorithm:

- it did not provide a strong enough practical advantage over constant velocity
- it adds extra complexity around training, artifact handling, and operational stability
- it is harder to justify for a final course submission when the simpler algorithm already satisfies the project goal

Related notebook:

- `notebooks/ais_prediction_prep.ipynb`

## API Endpoints

- `GET /api/data`
  Query collected AIS data with optional `mmsi`, `start`, and `end` filters. Supports `format=json` and `format=csv` so the collected data can also be downloaded.

- `GET /api/vessels`
  Returns the latest known vessel state and latest prediction per vessel.

- `GET /api/status`
  Returns the latest ETL run status.

- `POST /api/run`
  Triggers one ETL cycle manually.

- `POST /api/train`
  Starts XGBoost retraining if training is enabled.

- `GET /`
  Serves the dashboard UI.

## Dashboard

The dashboard shows:

- active vessel count
- prediction count
- deployed prediction algorithm
- ETL status
- live vessel markers on the map
- projected trajectory overlays
- selected vessel details with both practical and technical information

Frontend note:

The dashboard is not built with Streamlit or React. It is a lightweight custom frontend served directly by FastAPI using HTML, CSS, JavaScript, and Leaflet.

## Environment Requirements

- Python `3.12` or compatible `3.x`
- PostgreSQL `13+` running locally on `localhost:5432`
- database `postgres` or another PostgreSQL database you configure via environment variables
- database user with permission to create tables, indexes, and constraints
- internet access for live Digitraffic MQTT ingestion

Python dependencies are installed from:

- root [requirements.txt](requirements.txt)
- ETL/app [ais_etl/requirements.txt](ais_etl/requirements.txt)

Main runtime dependencies:

- `psycopg2-binary`
- `pandas`
- `numpy`
- `xgboost`
- `fastapi`
- `uvicorn`
- `paho-mqtt`
- `python-dotenv`

Notebook and analysis dependencies included in the repository:

- `matplotlib`
- `pydeck`
- `notebook`
- `nbformat`

Environment variables can be loaded from `.env`.

Example:

```env
AIS_DB_NAME=postgres
AIS_DB_USER=postgres
AIS_DB_PASSWORD=your_database_password
AIS_DB_HOST=localhost
AIS_DB_PORT=5432
ETL_ACTIVE_MODEL=constant_velocity
ETL_ENABLE_TRAINING=0
ETL_ENABLE_INGESTOR=1
ETL_INTERVAL_SECONDS=30
ETL_LOOKBACK_SECONDS=1800
ETL_MAX_GAP_SECONDS=600
ETL_MAX_DELTA_DEG=0.1
HOST=0.0.0.0
PORT=8000
```

## Deployment / Setup

These steps are sufficient to deploy the project locally for grading or demonstration. The only external service required is a local PostgreSQL server.

### Grader quick start

From a fresh clone, run these commands in the repository root:

```bash
python3 -m venv .venv
source .venv/bin/activate
python3 -m pip install -r requirements.txt
cp .env.example .env
```

Edit `.env` so the `AIS_DB_*` values match the local PostgreSQL setup. For the default setup, only this line usually needs changing:

```env
AIS_DB_PASSWORD=your_postgres_password
```

Create or reuse the `postgres` database, then initialize the schema:

```bash
createdb postgres 2>/dev/null || true
psql -U postgres -d postgres -f sql/schema.sql
psql -U postgres -d postgres -f ais_etl/migrations/001_add_predictions.sql
```

Start the project:

```bash
./scripts/run.sh
```

The script activates `.venv` if present, checks Python dependencies, runs pytest, starts the ETL/API server, and opens the dashboard at:

```text
http://127.0.0.1:8000/
```

If PostgreSQL is not running or the `.env` credentials are wrong, startup stops with a database connection error.

### Step-by-step setup

Use these expanded steps if you want to inspect each part of the setup.

#### 1. Create a virtual environment and install dependencies

```bash
python3 -m venv .venv
source .venv/bin/activate
python3 -m pip install -r requirements.txt
```

#### 2. Create or choose a PostgreSQL database

If you use the default local setup from this project, the database and user are both `postgres`.

Example:

```bash
createdb postgres
```

If the database already exists, reuse it and set the corresponding environment variables.

#### 3. Initialize the database schema

Run the base schema:

```bash
psql -U postgres -d postgres -f sql/schema.sql
```

If you want to apply the prediction schema migration explicitly for an existing database, run:

```bash
psql -U postgres -d postgres -f ais_etl/migrations/001_add_predictions.sql
```

The hardening migration is optional for a fresh database because the current base schema already includes the same constraints:

```bash
psql -U postgres -d postgres -f sql/migrations/harden_schema.sql
```

#### 4. Configure environment variables

Create a `.env` file in the repository root or export variables manually before starting the application.

```bash
cp .env.example .env
```

Minimum required variables for a default local deployment:

```env
AIS_DB_PASSWORD=your_database_password
ETL_ACTIVE_MODEL=constant_velocity
ETL_ENABLE_TRAINING=0
ETL_ENABLE_INGESTOR=1
```

#### 5. Run tests and start the application

Run the ETL checks directly:

```bash
python3 -m pytest
```

Use the clean startup script to run tests first, then start the server and open the dashboard:

```bash
./scripts/run.sh
```

The Python module entrypoint also runs pytest first if you start it directly:

```bash
python3 -m ais_etl
```

Set `ETL_RUN_TESTS_ON_STARTUP=0` only when you intentionally want to skip startup tests.

After tests pass, the application starts:

- the MQTT ingestor in a background thread
- the ETL loop in a background thread
- the FastAPI server in the foreground

## Run Modes

### Live mode with browser

```bash
source .venv/bin/activate
./scripts/run.sh
```

Because the default server host is `0.0.0.0`, the dashboard can also be opened from another device on the same LAN:

```text
http://<your-local-ip>:8000/
```

### Preview mode

Use this when you want to inspect the dashboard or API without waiting for live MQTT data:

```bash
source .venv/bin/activate
ETL_ENABLE_INGESTOR=0 ETL_ENABLE_TRAINING=0 ./scripts/run.sh
```

### Optional training mode

The repository also contains an experimental XGBoost training path. This is not required for the deployed final project, but can be enabled for experimentation.

```bash
source .venv/bin/activate
ETL_ACTIVE_MODEL=xgboost ETL_ENABLE_TRAINING=1 ./scripts/run.sh
```

## Deployment Notes

- Default web server bind: `0.0.0.0:8000`
- Default ETL interval: `30` seconds
- Default ETL lookback window: `30` minutes
- Default deployed model: `constant_velocity`
- The application can initialize missing tables on startup, but running the SQL schema files explicitly is recommended for deployment clarity.
- Internet access is required only for live Digitraffic ingestion. Preview mode works without the live feed.
- The dashboard and API are served by the same FastAPI application.

## What The ETL Does

At a high level, the ETL loop:

1. reads recent AIS records from PostgreSQL
2. sorts and groups them per vessel
3. computes recent movement features such as deltas and motion gaps
4. predicts the next position
5. stores results in `ais_predictions`

## Querying And Downloading Collected Data

Examples:

Query one vessel for a time interval as JSON:

```text
/api/data?mmsi=256903000&start=2026-04-13T12:00:00Z&end=2026-04-13T14:00:00Z
```

Download the same result as CSV:

```text
/api/data?mmsi=256903000&start=2026-04-13T12:00:00Z&end=2026-04-13T14:00:00Z&format=csv
```

Returned data includes:

- raw AIS message fields
- vessel metadata when available
- prediction outputs when available
- prediction deltas and algorithm name

## Documentation And FAIR / Governance Notes

The project is based on public maritime traffic data and does not process personal data. Raw source records are preserved for traceability. PostgreSQL schemas and the API structure make the data easier to find, access, and reuse.

Supporting documentation exists under `docs/`, and analysis/model work is documented in the notebooks.

## Course Requirement Coverage

Based on the implemented system, this project currently covers the main expected data engineering deliverables:

- `External data source`: yes
- `Database storage`: yes
- `ETL pipeline`: yes
- `Prediction logic`: yes
- `API`: yes
- `Frontend / visualization`: yes
- `Documentation`: yes
- `Version control workflow`: yes, through GitLab branches and merge requests

## Remaining Caveats

The project is in good submission shape, but these are the remaining weaker spots:

- automated tests cover the ETL path, but not the live MQTT connection or browser dashboard behavior
- generated documentation under `docs/` may still reflect earlier design iterations, while the final implementation uses FastAPI + Leaflet
- the dashboard and frontend are intentionally lightweight and modularized for course-project maintainability, not as a large-scale production frontend architecture
