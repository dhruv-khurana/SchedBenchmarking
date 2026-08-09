#!/usr/bin/env bash
# Example: one stress-ng CPU run under EEVDF, wrapped in perf stat, traced with
# Perfetto against a remote traced/traced_probes on macmini02.
# See docs/PerfettoGuide.md for the SSH tunnel this depends on.
set -euo pipefail

sudo perf stat -- python3 -m schedbench.main \
    -s EEVDF -S stress_ng -b cpu \
    -t 10 --timeout 120 \
    --perfetto --perfetto-host macmini02 \
    --perfetto-port 9001 --perfetto-forward-port 9001
