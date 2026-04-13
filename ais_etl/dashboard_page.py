"""Assembled HTML page for the AIS dashboard."""

from ais_etl.dashboard_markup import DASHBOARD_MARKUP
from ais_etl.dashboard_script_app import DASHBOARD_SCRIPT_APP
from ais_etl.dashboard_script_utils import DASHBOARD_SCRIPT_UTILS
from ais_etl.dashboard_styles import DASHBOARD_STYLES

DASHBOARD_HTML = f"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="UTF-8">
<meta name="viewport" content="width=device-width, initial-scale=1.0">
<title>AIS Analytics Dashboard</title>
<link rel="preconnect" href="https://fonts.googleapis.com">
<link rel="preconnect" href="https://fonts.gstatic.com" crossorigin>
<link href="https://fonts.googleapis.com/css2?family=IBM+Plex+Sans:wght@400;500;600;700&family=IBM+Plex+Mono:wght@400;500&display=swap" rel="stylesheet">
<link rel="stylesheet" href="https://unpkg.com/leaflet@1.9.4/dist/leaflet.css"/>
<script src="https://unpkg.com/leaflet@1.9.4/dist/leaflet.js"></script>
<style>
{DASHBOARD_STYLES}
</style>
</head>
<body>
{DASHBOARD_MARKUP}
<script>
{DASHBOARD_SCRIPT_UTILS}

{DASHBOARD_SCRIPT_APP}
</script>
</body>
</html>"""
