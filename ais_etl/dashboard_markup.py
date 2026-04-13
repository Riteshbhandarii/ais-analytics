"""Static HTML markup for the AIS dashboard body."""

DASHBOARD_MARKUP = """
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
        <button class="btn btn-secondary" id="refresh-button" onclick="refresh()">Refresh</button>
        <button class="btn btn-secondary" id="download-button" onclick="downloadCsv()">Download CSV</button>
        <button class="btn btn-secondary" id="train-button" onclick="triggerTrain()">Retrain</button>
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
"""
