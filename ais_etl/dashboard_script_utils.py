"""JavaScript utilities for the AIS dashboard."""

DASHBOARD_SCRIPT_UTILS = """
const NAV_STATUS_LABELS = {
  0: 'Under way',
  1: 'At anchor',
  2: 'Not under command',
  3: 'Restricted manoeuvrability',
  4: 'Constrained by draught',
  5: 'Moored',
  6: 'Aground',
  7: 'Fishing',
  8: 'Under sail',
  15: 'Undefined'
};

function speedColor(sog) {
  if (sog == null || sog < 1) return '#94a3b8';
  if (sog < 8) return '#0b7285';
  if (sog < 15) return '#2f855a';
  return '#d97745';
}

function parseUtc(value) {
  if (!value) return null;
  const normalized = value.includes('T') ? value : value.replace(' ', 'T');
  const parsed = new Date(normalized);
  return Number.isNaN(parsed.getTime()) ? null : parsed;
}

function formatNumber(value, digits = 1, suffix = '') {
  if (value == null || Number.isNaN(Number(value))) return '-';
  return `${Number(value).toFixed(digits)}${suffix}`;
}

function formatModelName(name) {
  if (!name) return '-';
  return String(name)
    .split('_')
    .filter(Boolean)
    .map((part) => part.charAt(0).toUpperCase() + part.slice(1))
    .join(' ');
}

function formatTime(value) {
  const parsed = parseUtc(value);
  if (!parsed) return '-';
  return parsed.toLocaleString([], {
    year: 'numeric',
    month: 'short',
    day: '2-digit',
    hour: '2-digit',
    minute: '2-digit',
    second: '2-digit',
    hour12: false,
    timeZone: 'UTC'
  }) + ' UTC';
}

function formatRelativeTime(value) {
  const parsed = parseUtc(value);
  if (!parsed) return '-';

  const deltaSeconds = Math.max(0, Math.round((Date.now() - parsed.getTime()) / 1000));
  if (deltaSeconds < 60) return `${deltaSeconds}s ago`;

  const deltaMinutes = Math.round(deltaSeconds / 60);
  if (deltaMinutes < 60) return `${deltaMinutes} min ago`;

  const deltaHours = Math.round(deltaMinutes / 60);
  if (deltaHours < 24) return `${deltaHours} h ago`;

  const deltaDays = Math.round(deltaHours / 24);
  return `${deltaDays} d ago`;
}

function directionFromBearing(angle) {
  if (angle == null || Number.isNaN(Number(angle))) return '-';
  const normalized = ((Number(angle) % 360) + 360) % 360;
  const directions = ['North', 'Northeast', 'East', 'Southeast', 'South', 'Southwest', 'West', 'Northwest'];
  return directions[Math.round(normalized / 45) % 8];
}

function directionFromDelta(dLat, dLon) {
  if (dLat == null || dLon == null) return '-';
  if (Math.abs(dLat) < 1e-9 && Math.abs(dLon) < 1e-9) return 'Same position';
  const bearing = (Math.atan2(dLon, dLat) * 180 / Math.PI + 360) % 360;
  return directionFromBearing(bearing);
}

function haversineKm(lat1, lon1, lat2, lon2) {
  if ([lat1, lon1, lat2, lon2].some((value) => value == null || Number.isNaN(Number(value)))) {
    return null;
  }

  const toRad = (degrees) => Number(degrees) * Math.PI / 180;
  const earthRadiusKm = 6371;
  const dLat = toRad(Number(lat2) - Number(lat1));
  const dLon = toRad(Number(lon2) - Number(lon1));
  const a =
    Math.sin(dLat / 2) ** 2 +
    Math.cos(toRad(lat1)) * Math.cos(toRad(lat2)) * Math.sin(dLon / 2) ** 2;

  return 2 * earthRadiusKm * Math.atan2(Math.sqrt(a), Math.sqrt(1 - a));
}

function formatDistance(distanceKm) {
  if (distanceKm == null || Number.isNaN(Number(distanceKm))) return '-';
  if (distanceKm < 0.1) return `${Math.round(distanceKm * 1000)} m`;
  if (distanceKm < 10) return `${distanceKm.toFixed(1)} km`;
  return `${distanceKm.toFixed(0)} km`;
}

function navStatusName(value) {
  if (value == null) return 'Unknown';
  return NAV_STATUS_LABELS[value] || String(value);
}

function describeFreshness(vessels) {
  const times = vessels
    .map((v) => parseUtc(v.ais_time))
    .filter(Boolean)
    .sort((a, b) => b.getTime() - a.getTime());

  if (!times.length) {
    return { label: 'No live AIS rows loaded yet.', selection: 'No vessel selected' };
  }

  const newest = times[0];
  const ageSeconds = Math.max(0, Math.round((Date.now() - newest.getTime()) / 1000));
  const freshness = ageSeconds < 90
    ? `Feed freshness ${ageSeconds}s`
    : ageSeconds < 300
      ? `Feed freshness ${Math.round(ageSeconds / 60)} min`
      : `Feed freshness ${Math.round(ageSeconds / 60)} min (stale)`;

  return {
    label: freshness,
    selection: `Latest AIS ${newest.toLocaleTimeString([], { hour: '2-digit', minute: '2-digit', second: '2-digit' })}`
  };
}

function makeIcon(sog, course, heading) {
  const color = speedColor(sog);
  const direction = course != null && course >= 0 && course <= 360 ? course : heading;
  const rotation = direction != null && direction >= 0 && direction <= 360 ? direction : 0;
  const svg = `
    <svg xmlns="http://www.w3.org/2000/svg" width="34" height="40" viewBox="0 0 34 40">
      <g transform="translate(17,20) rotate(${rotation}) translate(-17,-20)">
        <ellipse cx="17" cy="31.4" rx="8.8" ry="4.2" fill="rgba(16,39,54,0.18)" />
        <path d="M17 3 L26 19.5 L21.2 30.5 L17 36 L12.8 30.5 L8 19.5 Z" fill="${color}" stroke="#123246" stroke-width="2.4" />
        <path d="M17 9.4 L20.2 16.1 L17 14.3 L13.8 16.1 Z" fill="#f8fafc" />
      </g>
    </svg>
  `;
  return L.divIcon({
    html: svg,
    className: '',
    iconSize: [34, 40],
    iconAnchor: [17, 32]
  });
}

function navStatusLabel(value) {
  if (value == null) return '-';
  return NAV_STATUS_LABELS[value] ? `${NAV_STATUS_LABELS[value]} (${value})` : String(value);
}

function markerPopup(vessel) {
  return `<strong>${vessel.vessel_name || 'Unnamed vessel'}</strong><br>MMSI ${vessel.mmsi}<br>Algorithm ${formatModelName(vessel.model_name)}<br>SOG ${formatNumber(vessel.sog, 1, ' kn')}`;
}

function animateMarker(marker, fromLat, fromLon, toLat, toLon, duration, animationFrames) {
  const key = marker._leaflet_id;
  if (animationFrames[key]) cancelAnimationFrame(animationFrames[key]);

  const start = performance.now();

  function step(now) {
    const t = Math.min((now - start) / duration, 1);
    const eased = t < 0.5 ? 2 * t * t : -1 + (4 - 2 * t) * t;
    const currentLat = fromLat + (toLat - fromLat) * eased;
    const currentLon = fromLon + (toLon - fromLon) * eased;
    marker.setLatLng([currentLat, currentLon]);
    if (t < 1) animationFrames[key] = requestAnimationFrame(step);
  }

  animationFrames[key] = requestAnimationFrame(step);
}
"""
