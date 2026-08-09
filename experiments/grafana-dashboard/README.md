# VM Task Manager — live system + per-process metrics in Grafana

A self-contained stack that replicates Task Manager in a browser:

- node_exporter     -> host CPU, memory, disk, network  (Performance tab)
- process_exporter  -> per-process CPU and memory       (Processes tab)
- Prometheus        -> scrapes both every 2 seconds, stores the history
- Grafana           -> the live, auto-refreshing dashboard

## Folder layout

    vm-monitor/
    ├── docker-compose.yml
    ├── prometheus/prometheus.yml          # scrapes node + process exporters
    ├── process-exporter/config.yml        # "track every process"
    └── grafana/
        ├── provisioning/                  # datasource + dashboard loader
        └── dashboards/vm-task-manager.json

## One thing to check first

Open `prometheus/prometheus.yml` and confirm the IP under the `node` job is this
server's IP (currently `169.233.140.44`). Change it if the server differs.
(The `process` job uses a service name, so it needs no IP.)

## Run it

    cd experiments/grafana-dashboard
    docker compose up -d

Four containers start. Then open Grafana:

- Grafana:    http://<server>:3000     (login: admin / admin)
- Prometheus: http://<server>:9090     (Status -> Targets: node + process UP)

From a laptop:

    ssh -L 3000:localhost:3000 you@169.233.140.44
    # then open http://localhost:3000

## What's on the dashboard

- Top row: CPU usage gauge, memory used gauge, total process count
- Processes: "Top processes — CPU" and "Top processes — memory" (sorted tables)
- Performance: per-core CPU, memory %, load average, disk I/O, network I/O

## Notes

- The CPU % in the process table is percent of ONE core, so a busy multi-threaded
  process can read above 100% — that's expected.
- Processes are grouped by command name, so several `python` workers show as one
  `python` row. Edit `process-exporter/config.yml` if you want different grouping.

## Stop it

    docker compose down        # keeps stored metrics
    docker compose down -v      # also wipes stored metrics + Grafana db

## Carbon emissions (Electricity Maps)

1. Get a free personal API token at https://api-portal.electricitymaps.com
2. `cp .env.example .env` and paste the token in (zone default: US-CAL-CISO)
3. `docker compose up -d carbon_exporter && docker compose restart prometheus`
4. Sanity check: `curl -s localhost:9877/metrics` should show
   `electricitymaps_carbon_intensity_gco2eq_per_kwh`

The "CPU carbon emission rate" panel multiplies live RAPL package watts by the
grid intensity — it covers the CPU package only, not the whole machine (no
PSU/board overhead), so treat it as a lower bound.
