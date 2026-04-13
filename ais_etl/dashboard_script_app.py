"""Main dashboard application JavaScript."""

DASHBOARD_SCRIPT_APP = """
const map = L.map('map', { zoomControl: false, preferCanvas: true }).setView([60.3, 22.6], 7);
L.control.zoom({ position: 'bottomright' }).addTo(map);
L.tileLayer('https://{s}.basemaps.cartocdn.com/rastertiles/voyager/{z}/{x}/{y}{r}.png', {
  attribution: '&copy; OpenStreetMap &copy; CARTO',
  maxZoom: 18
}).addTo(map);

const markers = {};
const arrows = {};
const animationFrames = {};
let selectedMmsi = null;
let hasFitBounds = false;

function updateStatus(status) {
  const state = status.error ? `Error: ${status.error}` : (status.status || 'No run yet');
  document.getElementById('pipeline-state').textContent = state;
  document.getElementById('status-extracted').textContent = status.extracted ?? '-';
  document.getElementById('status-cleaned').textContent = status.cleaned ?? '-';
  document.getElementById('status-predicted').textContent = status.predicted ?? '-';
  document.getElementById('status-elapsed').textContent =
    status.elapsed_sec != null ? `${Number(status.elapsed_sec).toFixed(2)} s` : '-';
  document.getElementById('etl-summary').textContent =
    status.predicted != null ? `${status.predicted} rows` : state;
  document.getElementById('etl-duration').textContent =
    status.elapsed_sec != null ? `Completed in ${Number(status.elapsed_sec).toFixed(2)} seconds.` : 'Scheduled or manual execution status.';
}

function updateDownloadButtonLabel() {
  const button = document.getElementById('download-button');
  if (!button) return;
  button.textContent = selectedMmsi ? 'Vessel CSV' : 'Download CSV';
}

function showInfo(vessel) {
  selectedMmsi = String(vessel.mmsi);
  updateDownloadButtonLabel();
  document.getElementById('detail-empty').classList.add('hidden');
  document.getElementById('detail-content').classList.remove('hidden');

  const dLat = vessel.pred_next_latitude != null && vessel.latitude != null
    ? Number(vessel.pred_next_latitude) - Number(vessel.latitude)
    : null;
  const dLon = vessel.pred_next_longitude != null && vessel.longitude != null
    ? Number(vessel.pred_next_longitude) - Number(vessel.longitude)
    : null;
  const predictedDistanceKm = haversineKm(
    vessel.latitude,
    vessel.longitude,
    vessel.pred_next_latitude,
    vessel.pred_next_longitude
  );
  const projectedDirection = directionFromDelta(dLat, dLon);
  const travelDirection = directionFromBearing(vessel.cog != null ? vessel.cog : vessel.heading);
  const statusName = navStatusName(vessel.nav_status);
  const speedText = vessel.sog != null ? formatNumber(vessel.sog, 1, ' kn') : 'Unknown speed';
  const movementSummary =
    travelDirection === '-'
      ? `Moving at ${speedText}`
      : `Moving ${travelDirection.toLowerCase()} at ${speedText}`;
  const shiftSummary =
    predictedDistanceKm == null || projectedDirection === '-'
      ? 'No prediction available'
      : `${formatDistance(predictedDistanceKm)} toward ${projectedDirection.toLowerCase()}`;

  document.getElementById('selection-state').textContent = vessel.vessel_name || `MMSI ${vessel.mmsi}`;
  document.getElementById('info-name').textContent = vessel.vessel_name || 'Unnamed vessel';
  document.getElementById('info-subtitle').textContent = `MMSI ${vessel.mmsi}`;
  document.getElementById('info-status-pill').textContent = statusName;
  document.getElementById('info-speed-pill').textContent = speedText;
  document.getElementById('info-direction-pill').textContent =
    projectedDirection !== '-' && projectedDirection !== 'Same position'
      ? `Toward ${projectedDirection}`
      : (travelDirection !== '-' ? travelDirection : 'Direction unknown');
  document.getElementById('info-status').textContent = statusName;
  document.getElementById('info-last-update').textContent =
    vessel.ais_time ? `${formatRelativeTime(vessel.ais_time)} (${formatTime(vessel.ais_time)})` : '-';
  document.getElementById('info-movement').textContent = movementSummary;
  document.getElementById('info-shift').textContent = shiftSummary;
  document.getElementById('info-model').textContent = formatModelName(vessel.model_name);
  document.getElementById('info-mmsi').textContent = vessel.mmsi;
  document.getElementById('info-type').textContent = vessel.vessel_type || '-';
  document.getElementById('info-position').textContent =
    `${formatNumber(vessel.latitude, 5)}, ${formatNumber(vessel.longitude, 5)}`;
  document.getElementById('info-pred-position').textContent =
    `${formatNumber(vessel.pred_next_latitude, 5)}, ${formatNumber(vessel.pred_next_longitude, 5)}`;
  document.getElementById('info-heading').textContent =
    `${formatNumber(vessel.cog, 1, ' deg')} / ${vessel.heading != null ? vessel.heading + ' deg' : '-'}`;
  document.getElementById('info-nav').textContent = navStatusLabel(vessel.nav_status);
  document.getElementById('info-gap').textContent = vessel.delta_time_sec != null ? `${Math.round(vessel.delta_time_sec)} s` : '-';
}

function clearSelectionIfMissing(vessels) {
  if (!selectedMmsi) return;
  const selected = vessels.find((v) => String(v.mmsi) === selectedMmsi);
  if (!selected) {
    selectedMmsi = null;
    updateDownloadButtonLabel();
    document.getElementById('selection-state').textContent = 'No vessel selected';
    document.getElementById('detail-empty').classList.remove('hidden');
    document.getElementById('detail-content').classList.add('hidden');
    return;
  }
  showInfo(selected);
}

function updateSummary(vessels) {
  const predictionCount = vessels.filter(
    (v) => v.pred_next_latitude != null && v.pred_next_longitude != null
  ).length;
  const freshness = describeFreshness(vessels);

  document.getElementById('vessel-count').textContent = String(vessels.length);
  document.getElementById('prediction-count').textContent = String(predictionCount);
  document.getElementById('prediction-note').textContent = predictionCount
    ? 'Forecasts available for active vessels.'
    : 'Prediction rows will appear after ETL writes.';
  document.getElementById('freshness-chip').textContent = freshness.label;
  document.getElementById('last-update').textContent = `Dashboard refresh ${new Date().toLocaleTimeString([], { hour: '2-digit', minute: '2-digit', second: '2-digit' })}`;

  if (!selectedMmsi) {
    document.getElementById('selection-state').textContent = freshness.selection;
  }

  if (vessels.length > 0 && vessels[0].model_name) {
    const algorithmName = formatModelName(vessels[0].model_name);
    document.getElementById('model-badge').textContent = algorithmName;
    document.getElementById('model-note').textContent = `${algorithmName} is the deployed prediction algorithm.`;
  }
}

async function refreshStatus() {
  const response = await fetch('/api/status');
  const status = await response.json();
  updateStatus(status);
}

function downloadCsv() {
  const button = document.getElementById('download-button');
  button.disabled = true;

  const params = new URLSearchParams({
    format: 'csv',
    limit: selectedMmsi ? '5000' : '1000'
  });

  if (selectedMmsi) {
    params.set('mmsi', selectedMmsi);
  }

  const url = `/api/data?${params.toString()}`;
  const link = document.createElement('a');
  link.href = url;
  link.style.display = 'none';
  document.body.appendChild(link);
  link.click();
  link.remove();

  document.getElementById('status-bar').textContent = selectedMmsi
    ? `Downloading CSV for vessel ${selectedMmsi}.`
    : 'Downloading latest collected AIS rows as CSV.';

  window.setTimeout(() => {
    button.disabled = false;
  }, 600);
}

async function refresh() {
  const refreshButton = document.getElementById('refresh-button');
  refreshButton.disabled = true;
  try {
    const [vesselResponse, statusResponse] = await Promise.all([
      fetch('/api/vessels'),
      fetch('/api/status')
    ]);

    const vesselPayload = await vesselResponse.json();
    const statusPayload = await statusResponse.json();
    const vessels = vesselPayload.vessels || [];
    const seen = new Set();
    const bounds = [];

    updateDownloadButtonLabel();
    updateSummary(vessels);
    updateStatus(statusPayload);
    document.getElementById('status-bar').textContent = 'Dashboard synced with API endpoints.';

    for (const vessel of vessels) {
      const key = String(vessel.mmsi);
      seen.add(key);

      const lat = Number(vessel.latitude);
      const lon = Number(vessel.longitude);
      if (Number.isNaN(lat) || Number.isNaN(lon)) continue;
      bounds.push([lat, lon]);

      const targetLat = vessel.pred_next_latitude != null ? Number(vessel.pred_next_latitude) : lat;
      const targetLon = vessel.pred_next_longitude != null ? Number(vessel.pred_next_longitude) : lon;

      if (!markers[key]) {
        markers[key] = L.marker([lat, lon], { icon: makeIcon(vessel.sog, vessel.heading) }).addTo(map);
      } else {
        markers[key].setLatLng([lat, lon]);
        markers[key].setIcon(makeIcon(vessel.sog, vessel.heading));
      }

      markers[key]
        .bindPopup(markerPopup(vessel))
        .off('click')
        .on('click', () => showInfo(vessel));

      animateMarker(markers[key], lat, lon, targetLat, targetLon, 30000, animationFrames);

      const horizonSteps = 30;
      const maxGapSeconds = 60;
      if (
        vessel.pred_next_latitude != null &&
        vessel.pred_next_longitude != null &&
        (vessel.delta_time_sec == null || vessel.delta_time_sec <= maxGapSeconds)
      ) {
        const dLat = Number(vessel.pred_next_latitude) - Number(vessel.latitude);
        const dLon = Number(vessel.pred_next_longitude) - Number(vessel.longitude);
        const projectedLat = lat + dLat * horizonSteps;
        const projectedLon = lon + dLon * horizonSteps;

        if (!Number.isNaN(projectedLat) && !Number.isNaN(projectedLon)) {
          if (arrows[key]) map.removeLayer(arrows[key]);
          arrows[key] = L.polyline([[lat, lon], [projectedLat, projectedLon]], {
            color: '#d97745',
            weight: 3,
            opacity: 0.92,
            dashArray: '7 6'
          }).addTo(map);
        }
      } else if (arrows[key]) {
        map.removeLayer(arrows[key]);
        delete arrows[key];
      }
    }

    for (const key of Object.keys(markers)) {
      if (!seen.has(key)) {
        map.removeLayer(markers[key]);
        delete markers[key];
        if (arrows[key]) {
          map.removeLayer(arrows[key]);
          delete arrows[key];
        }
      }
    }

    clearSelectionIfMissing(vessels);

    if (!hasFitBounds && bounds.length > 3) {
      map.fitBounds(bounds, { padding: [28, 28] });
      hasFitBounds = true;
    }
  } catch (error) {
    document.getElementById('status-bar').textContent = `Dashboard refresh failed: ${error}`;
  } finally {
    refreshButton.disabled = false;
  }
}

async function runEtl() {
  const button = document.getElementById('etl-button');
  button.disabled = true;
  document.getElementById('status-bar').textContent = 'Running ETL cycle...';
  try {
    const response = await fetch('/api/run', { method: 'POST' });
    const data = await response.json();
    updateStatus(data);
    document.getElementById('status-bar').textContent =
      data.predicted != null
        ? `ETL completed: ${data.predicted} predictions written in ${Number(data.elapsed_sec || 0).toFixed(2)} s.`
        : (data.status || 'ETL request finished.');
    await refresh();
  } catch (error) {
    document.getElementById('status-bar').textContent = `ETL error: ${error}`;
  } finally {
    button.disabled = false;
  }
}

async function triggerTrain() {
  const button = document.getElementById('train-button');
  button.disabled = true;
  try {
    const response = await fetch('/api/train', { method: 'POST' });
    const data = await response.json();
    document.getElementById('status-bar').textContent = data.status || 'Training request finished.';
  } catch (error) {
    document.getElementById('status-bar').textContent = `Training error: ${error}`;
  } finally {
    button.disabled = false;
  }
}

refresh();
refreshStatus();
setInterval(refresh, 30000);
"""
