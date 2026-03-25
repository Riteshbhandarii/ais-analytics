# AIS Analytics

AIS Analytics is a data engineering project for collecting live AIS vessel data from Digitraffic's Marine Traffic MQTT feed and storing it in PostgreSQL for later analysis, visualization, and trajectory prediction.

## Current Scope

The repository currently contains the ingestion and storage layer of the project and the first trajectory-prediction preparation notebook:

- connects to Digitraffic Marine Traffic MQTT over secure websockets
- subscribes to live vessel location and metadata topics
- stores vessel metadata in PostgreSQL
- stores historical AIS position messages in PostgreSQL
- prepares and evaluates short-horizon vessel trajectory prediction approaches in a notebook

This is the data collection foundation for the later project stages such as map visualization, prediction, and API access.

## Repository Structure

- `src/ais_analytics/`: Python application code
- `sql/`: SQL schema files
- `docs/`: project documentation and architecture files
- `notebooks/ais_prediction_prep.ipynb`: trajectory prediction preparation and model comparison notebook
- `requirements.txt`: Python dependencies

## Trajectory Prediction Status

The current prediction work is documented in [notebooks/ais_prediction_prep.ipynb](/Users/riteshbhandari/Documents/Dokumentit%20%E2%80%93%20Ritesh%20-%20MacBook%20Pro/GitHub/ais-analytics/notebooks/ais_prediction_prep.ipynb).

Tested approaches:

- `naive persistence`: predicts that the next vessel position is the current position
- `constant velocity`: predicts the next vessel position by repeating the most recent observed movement step
- `linear regression`: lightweight trained baseline on engineered features
- `xgboost residual correction`: tree-based model that learns a correction on top of the velocity baseline

Feature engineering currently includes:

- recent position and speed deltas
- second-lag movement features
- course-change features
- acceleration-style speed change features
- short rolling variability features
- vessel type and navigation status context

## Current Model Choice

`constant velocity` is the selected deployment algorithm for the current project stage.

Why this is the best choice for now:

- it predicts vessel movement forward, which fits the project goal better than `naive persistence`
- it performed strongly on ordinary next-step vessel movement
- it is simple, explainable, and cheap to run in near-real-time
- it is a better fit for a data engineering project than forcing a heavier ML solution without a clear gain

Why `naive persistence` was not selected as the main deployment algorithm:

- it was the safest fallback in some validation views
- however, it predicts no movement, so it is weaker for actual trajectory visualization

Why `xgboost` was not selected:

- it was tested and was competitive in some comparisons
- however, it did not provide a clear enough overall advantage to justify replacing the simpler constant velocity approach
- stronger feature engineering and additional tuning would likely be needed before XGBoost becomes the better choice

## Saved Prediction Artifact

The notebook currently saves the selected prediction algorithm as:

- `models/constant_velocity.pkl`

This artifact is intentionally simple because `constant velocity` is a rule-based prediction algorithm, not a trained ML model with learned weights.

The saved artifact currently stores:

- the model name and type
- the required input columns
- the prediction rule used by the ETL or serving layer

The next implementation step is to build ETL and serving code around this artifact so fresh AIS data can be turned into near-real-time predictions and visualized on a map.

## Data Model


Tables:

- `vessels`: one row per vessel, storing static or slowly changing metadata such as MMSI, vessel name, IMO, callsign, and vessel type
- `ais_messages`: historical AIS movement data with timestamp, vessel MMSI, latitude, longitude, speed over ground, course over ground, heading, and navigation status

## Requirements

- Python 3.12 or compatible Python 3 version
- PostgreSQL running locally on `localhost:5432`
- a PostgreSQL database named `postgres`
- a PostgreSQL user named `postgres`
- internet access for the Digitraffic MQTT feed

## Environment Configuration

Database credentials are loaded from the `AIS_DB_PASSWORD` environment variable. The project supports loading this from a local `.env` file.

Example `.env`:

```env
AIS_DB_PASSWORD=your_database_password
```

## Setup

1. Install Python dependencies:

```bash
python3 -m pip install -r requirements.txt
```

2. Start PostgreSQL.

If PostgreSQL is installed with Homebrew and version 14 is in use:

```bash
brew services start postgresql@14
```

3. Create the database tables:

```bash
psql -U postgres -d postgres -f sql/schema.sql
```

## Run The Ingestor

Start the live AIS ingestor with:

```bash
PYTHONPATH=src python3 -m ais_analytics
```

When the application is running correctly, it should print messages similar to:

```text
Connecting to Digitraffic MQTT...
Connected to Digitraffic MQTT
Subscribed to location and metadata topics
AIS saved for MMSI ...
Metadata saved for MMSI ...
```

## Notes

- Internet is required for receiving live AIS data from Digitraffic.
- Internet is not required for writing to the local PostgreSQL database itself.

