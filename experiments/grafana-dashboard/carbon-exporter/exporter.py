#!/usr/bin/env python3
"""
Tiny Prometheus exporter for Electricity Maps grid carbon intensity.

Stdlib only — no pip installs, runs on a bare python:alpine image.

Polls  GET https://api.electricitymap.org/v3/carbon-intensity/latest?zone=<ZONE>
with the 'auth-token' header, caches the result for POLL_INTERVAL_SECONDS
(the free personal tier is rate-limited — do NOT poll every scrape), and
serves the value on :9877/metrics.

Env:
  ELECTRICITY_MAPS_TOKEN   required, free key from api-portal.electricitymaps.com
  ELECTRICITY_MAPS_ZONE    default US-CAL-CISO (California / CAISO)
  POLL_INTERVAL_SECONDS    default 300 (API data updates ~hourly anyway)

Exposes:
  electricitymaps_carbon_intensity_gco2eq_per_kwh{zone=...}
  electricitymaps_up                     1 if the last API call succeeded
  electricitymaps_data_timestamp_seconds unix time of the datapoint itself
"""

import json
import os
import sys
import time
import urllib.request
import urllib.error
from datetime import datetime
from http.server import HTTPServer, BaseHTTPRequestHandler

TOKEN = os.environ.get("ELECTRICITY_MAPS_TOKEN", "em_62j3HmVmTyMc7kDk6bAB5JMVRu7qVhQw")
ZONE = os.environ.get("ELECTRICITY_MAPS_ZONE", "US-CAL-CISO")
POLL_INTERVAL = int(os.environ.get("POLL_INTERVAL_SECONDS", "300"))
PORT = int(os.environ.get("EXPORTER_PORT", "9877"))
API_URL = "https://api.electricitymap.org/v3/carbon-intensity/latest?zone={zone}"

_cache = {"fetched_at": 0.0, "intensity": None, "data_ts": None, "up": 0}


def _parse_iso8601(s):
    try:
        return datetime.fromisoformat(s.replace("Z", "+00:00")).timestamp()
    except (ValueError, AttributeError):
        return None


def refresh_if_stale():
    now = time.time()
    if now - _cache["fetched_at"] < POLL_INTERVAL:
        return
    _cache["fetched_at"] = now  # even on failure, don't hammer the API
    req = urllib.request.Request(
        API_URL.format(zone=ZONE),
        headers={"auth-token": TOKEN, "User-Agent": "dhruv-sched-carbon-exporter"},
    )
    try:
        with urllib.request.urlopen(req, timeout=15) as resp:
            body = json.load(resp)
        _cache["intensity"] = float(body["carbonIntensity"])
        _cache["data_ts"] = _parse_iso8601(body.get("datetime", ""))
        _cache["up"] = 1
        print(f"[carbon-exporter] {ZONE}: {_cache['intensity']} gCO2eq/kWh", flush=True)
    except (urllib.error.URLError, urllib.error.HTTPError, KeyError,
            ValueError, json.JSONDecodeError, TimeoutError, OSError) as exc:
        # keep the last known intensity so the panel doesn't gap out,
        # but flip 'up' to 0 so staleness is visible
        _cache["up"] = 0
        print(f"[carbon-exporter] API fetch failed: {exc}", file=sys.stderr, flush=True)


def render_metrics():
    refresh_if_stale()
    lines = [
        "# HELP electricitymaps_up 1 if the last Electricity Maps API call succeeded.",
        "# TYPE electricitymaps_up gauge",
        f"electricitymaps_up {_cache['up']}",
    ]
    if _cache["intensity"] is not None:
        lines += [
            "# HELP electricitymaps_carbon_intensity_gco2eq_per_kwh "
            "Grid carbon intensity (lifecycle) in gCO2eq per kWh.",
            "# TYPE electricitymaps_carbon_intensity_gco2eq_per_kwh gauge",
            f'electricitymaps_carbon_intensity_gco2eq_per_kwh{{zone="{ZONE}"}} '
            f"{_cache['intensity']}",
        ]
    if _cache["data_ts"] is not None:
        lines += [
            "# HELP electricitymaps_data_timestamp_seconds Unix time of the datapoint.",
            "# TYPE electricitymaps_data_timestamp_seconds gauge",
            f"electricitymaps_data_timestamp_seconds {_cache['data_ts']}",
        ]
    return "\n".join(lines) + "\n"


class Handler(BaseHTTPRequestHandler):
    def do_GET(self):
        if self.path.rstrip("/") not in ("", "/metrics"):
            self.send_response(404)
            self.end_headers()
            return
        payload = render_metrics().encode()
        self.send_response(200)
        self.send_header("Content-Type", "text/plain; version=0.0.4")
        self.send_header("Content-Length", str(len(payload)))
        self.end_headers()
        self.wfile.write(payload)

    def log_message(self, fmt, *args):  # quiet the per-scrape access log
        pass


if __name__ == "__main__":
    if not TOKEN:
        print("[carbon-exporter] ELECTRICITY_MAPS_TOKEN is not set — "
              "get a free key at https://api-portal.electricitymaps.com "
              "and put it in the .env file next to docker-compose.yaml",
              file=sys.stderr, flush=True)
    print(f"[carbon-exporter] serving :{PORT}/metrics zone={ZONE} "
          f"poll_interval={POLL_INTERVAL}s", flush=True)
    HTTPServer(("0.0.0.0", PORT), Handler).serve_forever()
