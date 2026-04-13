"""CSS for the AIS dashboard."""

DASHBOARD_STYLES = """
  :root {
    --ink: #102736;
    --ink-soft: #4d6472;
    --sea: #0f536c;
    --sea-deep: #123246;
    --foam: #f5f1e8;
    --mist: #e7eef0;
    --panel: rgba(255, 252, 246, 0.92);
    --panel-border: rgba(16, 39, 54, 0.12);
    --accent: #0b7285;
    --accent-soft: #d8edf1;
    --signal: #d97745;
    --success: #2d8a5b;
    --warn: #c97b1b;
    --shadow: 0 24px 60px rgba(15, 38, 52, 0.16);
    --radius-lg: 24px;
    --radius-md: 18px;
    --radius-sm: 12px;
  }

  * { box-sizing: border-box; }

  html, body { height: 100%; margin: 0; }

  body {
    font-family: 'IBM Plex Sans', sans-serif;
    color: var(--ink);
    background:
      radial-gradient(circle at top left, rgba(11, 114, 133, 0.15), transparent 28%),
      radial-gradient(circle at top right, rgba(217, 119, 69, 0.11), transparent 26%),
      linear-gradient(180deg, #edf3f4 0%, var(--foam) 52%, #e4ecef 100%);
  }

  .page-shell {
    min-height: 100vh;
    padding: 22px;
    display: grid;
    grid-template-columns: 320px minmax(0, 1fr) 320px;
    gap: 18px;
  }

  .stack {
    display: flex;
    flex-direction: column;
    gap: 18px;
    min-height: 0;
  }

  .panel {
    background: var(--panel);
    border: 1px solid var(--panel-border);
    border-radius: var(--radius-lg);
    box-shadow: var(--shadow);
    backdrop-filter: blur(18px);
  }

  .hero-panel {
    padding: 24px;
    background:
      linear-gradient(160deg, rgba(18, 50, 70, 0.96), rgba(11, 114, 133, 0.88)),
      var(--panel);
    color: #f7fafb;
  }

  .eyebrow {
    font-size: 0.74rem;
    letter-spacing: 0.18em;
    text-transform: uppercase;
    font-weight: 600;
    color: rgba(247, 250, 251, 0.72);
    margin-bottom: 12px;
  }

  .hero-panel h1 {
    margin: 0 0 10px;
    font-size: clamp(1.9rem, 3vw, 2.6rem);
    line-height: 1.05;
    max-width: 11ch;
  }

  .hero-copy {
    margin: 0;
    color: rgba(247, 250, 251, 0.82);
    font-size: 0.98rem;
    line-height: 1.55;
  }

  .metric-grid {
    margin-top: 22px;
    display: grid;
    grid-template-columns: repeat(2, minmax(0, 1fr));
    gap: 12px;
  }

  .metric-card {
    background: rgba(255, 255, 255, 0.1);
    border: 1px solid rgba(255, 255, 255, 0.12);
    border-radius: var(--radius-md);
    padding: 14px 15px;
    min-height: 104px;
  }

  .metric-card span,
  .metric-card small {
    display: block;
  }

  .metric-card span {
    font-size: 0.78rem;
    text-transform: uppercase;
    letter-spacing: 0.12em;
    color: rgba(247, 250, 251, 0.68);
    margin-bottom: 10px;
  }

  .metric-card strong {
    display: block;
    font-size: 1.6rem;
    line-height: 1.05;
    margin-bottom: 6px;
  }

  .model-value {
    font-size: 1.18rem;
    line-height: 1.15;
    letter-spacing: -0.01em;
    overflow-wrap: anywhere;
  }

  .metric-card small {
    color: rgba(247, 250, 251, 0.74);
    line-height: 1.4;
    font-size: 0.8rem;
  }

  .metric-card.emphasis {
    background: rgba(255, 255, 255, 0.18);
  }

  .button-row {
    margin-top: 18px;
    display: grid;
    grid-template-columns: repeat(2, minmax(0, 1fr));
    gap: 10px;
  }

  .btn {
    appearance: none;
    border: 0;
    border-radius: 999px;
    padding: 11px 14px;
    font: inherit;
    font-size: 0.88rem;
    font-weight: 600;
    cursor: pointer;
    transition: transform 140ms ease, box-shadow 140ms ease, opacity 140ms ease;
  }

  .btn:hover { transform: translateY(-1px); }
  .btn:disabled { opacity: 0.6; cursor: wait; transform: none; }
  .btn-primary { background: #f7fafb; color: var(--sea-deep); box-shadow: inset 0 0 0 1px rgba(16, 39, 54, 0.1); }
  .btn-secondary { background: rgba(255, 255, 255, 0.14); color: #f7fafb; box-shadow: inset 0 0 0 1px rgba(255, 255, 255, 0.14); }

  .section-panel {
    padding: 20px 22px;
  }

  .section-head {
    display: flex;
    align-items: center;
    justify-content: space-between;
    gap: 14px;
    margin-bottom: 16px;
  }

  .section-head h2,
  .section-head h3 {
    margin: 0;
    font-size: 1rem;
    font-weight: 700;
  }

  .section-label {
    font-size: 0.74rem;
    letter-spacing: 0.14em;
    text-transform: uppercase;
    color: var(--ink-soft);
    font-weight: 600;
  }

  .status-table,
  .detail-grid {
    display: grid;
    gap: 10px;
  }

  .status-row,
  .detail-row {
    display: flex;
    align-items: baseline;
    justify-content: space-between;
    gap: 14px;
    border-bottom: 1px solid rgba(16, 39, 54, 0.08);
    padding-bottom: 10px;
  }

  .status-row:last-child,
  .detail-row:last-child {
    border-bottom: 0;
    padding-bottom: 0;
  }

  .status-row span,
  .detail-row span {
    color: var(--ink-soft);
    font-size: 0.9rem;
  }

  .status-row strong,
  .detail-row strong {
    text-align: right;
    font-weight: 600;
    font-size: 0.92rem;
    overflow-wrap: anywhere;
  }

  .legend {
    display: grid;
    gap: 12px;
  }

  .legend-item {
    display: flex;
    align-items: center;
    gap: 12px;
    font-size: 0.9rem;
    color: var(--ink-soft);
  }

  .swatch {
    width: 14px;
    height: 14px;
    border-radius: 999px;
    box-shadow: inset 0 0 0 1px rgba(16, 39, 54, 0.15);
  }

  .track-demo {
    width: 28px;
    height: 0;
    border-top: 3px dashed var(--signal);
  }

  .map-panel {
    display: grid;
    grid-template-rows: auto minmax(480px, 1fr) auto;
    min-height: calc(100vh - 44px);
    overflow: hidden;
  }

  .map-toolbar,
  .map-footer {
    padding: 18px 22px;
    display: flex;
    align-items: center;
    justify-content: space-between;
    gap: 16px;
  }

  .map-toolbar {
    border-bottom: 1px solid rgba(16, 39, 54, 0.08);
  }

  .map-toolbar h2 {
    margin: 4px 0 0;
    font-size: 1.35rem;
  }

  .map-subtitle {
    margin: 0;
    color: var(--ink-soft);
    font-size: 0.92rem;
  }

  .capsule-group {
    display: flex;
    flex-wrap: wrap;
    justify-content: flex-end;
    gap: 10px;
  }

  .capsule {
    padding: 8px 12px;
    border-radius: 999px;
    background: rgba(11, 114, 133, 0.09);
    color: var(--sea-deep);
    font-size: 0.83rem;
    font-weight: 600;
    white-space: nowrap;
  }

  .capsule.subtle {
    background: rgba(16, 39, 54, 0.06);
    color: var(--ink-soft);
  }

  #map {
    min-height: 480px;
    width: 100%;
  }

  .map-footer {
    border-top: 1px solid rgba(16, 39, 54, 0.08);
    font-size: 0.86rem;
    color: var(--ink-soft);
  }

  #status-bar {
    font-family: 'IBM Plex Mono', monospace;
    color: var(--sea-deep);
    font-size: 0.79rem;
  }

  .detail-panel h3 {
    margin: 0;
    font-size: 1.35rem;
  }

  .detail-subtitle {
    margin-top: 6px;
    color: var(--ink-soft);
    font-size: 0.92rem;
  }

  .detail-content {
    display: flex;
    flex-direction: column;
    gap: 18px;
  }

  .detail-pills {
    display: flex;
    flex-wrap: wrap;
    gap: 8px;
  }

  .detail-pill {
    display: inline-flex;
    align-items: center;
    padding: 7px 11px;
    border-radius: 999px;
    background: rgba(11, 114, 133, 0.08);
    color: var(--sea-deep);
    font-size: 0.8rem;
    font-weight: 600;
    line-height: 1;
  }

  .detail-section-title {
    font-size: 0.73rem;
    letter-spacing: 0.14em;
    text-transform: uppercase;
    color: var(--ink-soft);
    font-weight: 700;
    margin-top: 2px;
  }

  .detail-empty {
    color: var(--ink-soft);
    line-height: 1.6;
    font-size: 0.96rem;
  }

  .route-note {
    padding: 14px 16px;
    border-radius: var(--radius-md);
    background: linear-gradient(135deg, rgba(216, 237, 241, 0.9), rgba(255, 252, 246, 0.95));
    border: 1px solid rgba(11, 114, 133, 0.12);
    color: var(--sea-deep);
    font-size: 0.9rem;
    line-height: 1.5;
  }

  .pipeline-strip {
    display: grid;
    gap: 10px;
  }

  .pipeline-step {
    display: grid;
    grid-template-columns: 34px minmax(0, 1fr);
    gap: 12px;
    align-items: start;
  }

  .step-index {
    width: 34px;
    height: 34px;
    border-radius: 10px;
    display: grid;
    place-items: center;
    background: rgba(11, 114, 133, 0.1);
    color: var(--sea-deep);
    font-size: 0.86rem;
    font-weight: 700;
  }

  .pipeline-step strong {
    display: block;
    margin-bottom: 3px;
    font-size: 0.92rem;
  }

  .pipeline-step p {
    margin: 0;
    color: var(--ink-soft);
    font-size: 0.88rem;
    line-height: 1.45;
  }

  .leaflet-popup-content-wrapper,
  .leaflet-popup-tip {
    background: rgba(255, 252, 246, 0.95);
    color: var(--ink);
  }

  .leaflet-control-zoom a {
    color: var(--sea-deep);
  }

  .hidden { display: none; }

  @media (max-width: 1280px) {
    .page-shell {
      grid-template-columns: 300px minmax(0, 1fr);
    }

    .detail-column {
      grid-column: 1 / -1;
      display: grid;
      grid-template-columns: repeat(2, minmax(0, 1fr));
      gap: 18px;
    }

    .map-panel {
      min-height: 760px;
    }
  }

  @media (max-width: 920px) {
    .page-shell {
      grid-template-columns: 1fr;
      padding: 14px;
    }

    .detail-column {
      grid-template-columns: 1fr;
    }

    .map-panel {
      min-height: 72vh;
      grid-template-rows: auto minmax(420px, 1fr) auto;
    }

    .map-toolbar,
    .map-footer {
      flex-direction: column;
      align-items: flex-start;
    }

    .capsule-group {
      justify-content: flex-start;
    }

    .button-row,
    .metric-grid {
      grid-template-columns: 1fr;
    }
  }
"""
