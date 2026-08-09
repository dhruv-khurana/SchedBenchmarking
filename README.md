# SchedBenchmarking

Benchmarking harness for comparing Linux CPU schedulers — the in-kernel default
(EEVDF) against `sched_ext` BPF schedulers (`scx_rusty`, `scx_lavd`, `scx_bpfland`,
`scx_flow`, `scx_rlfifo`, `scx_simple`).

It drives four workload suites (NPB, stress-ng, sysbench, wrk/nginx), collects
`perf stat` counters, RAPL energy and CPU temperature, optionally records a
Perfetto trace of the run, and writes everything to CSV for plotting.

**Requires Linux** with `sched_ext` support, `perf`, and passwordless `sudo`.
Several modules import POSIX-only APIs, so the harness does not run on Windows or macOS.

## Repository layout

| Path | What it is |
|---|---|
| `schedbench/` | **The harness.** The entry point; see [docs/schedbench.md](docs/schedbench.md). |
| `tools/` | Standalone plotting/reporting scripts. Read from `results/`, write to `results/`. |
| `docs/` | Perfetto tracing guide and the `schedbench` package reference. |
| `results/` | **All output.** `csv/` (curated results), `csv/raw/` (fresh run output), `figures/`, `traces/`, `logs/`. |
| `data/` | Large workload inputs (video samples used by the ffmpeg experiment). |
| `npb-bin/` | Precompiled NAS Parallel Benchmark MPI binaries (`bt.A.4`, `bt.B.4`, `bt.C.4`). |
| `experiments/` | Self-contained side experiments, each with its own data and plots. |
| `config.pbtx`, `tracebox` | Perfetto trace config and the `tracebox` recorder binary. Both entry points expect these at the repo root. |

### `experiments/`

| Path | What it is |
|---|---|
| `doom/` | Doom FPS measurements per scheduler (MangoHud CSVs + plotting). |
| `ffmpeg/` | Video transcode workload driver; consumes `data/sample-*.mp4`. |
| `redis/` | redis-benchmark driver and results. |
| `cpp-trial/` | C++ RAPL-reading prototype (`main.cpp`, compiled `rapl_cpp`). |
| `pico-cluster/` | Results from a separate Pi-cluster run. Data only. |
| `grafana-dashboard/` | Docker Compose stack (Prometheus + Grafana + carbon exporter) for live monitoring. |

## Running a benchmark

Run from the repo root:

```bash
python3 -m schedbench.main -S stress_ng -b cpu -s EEVDF -t 3
```

Common flags:

| Flag | Meaning |
|---|---|
| `-S, --suite` | `npb`, `stress_ng`, `sysbench`, `wrk` |
| `-b, --benchmark` | Benchmark within the suite (e.g. `cpu`, `vm`, `io`, `matrix`) |
| `-s, --scheduler` | Single scheduler; omit to sweep all of them |
| `-t, --trials` | Repetitions per benchmark |
| `--timeout` | Workload duration in seconds |
| `-P, --perf` | `stat` / `sched` / `all` (NPB only; `sched` invalidates throughput) |
| `--rapl`, `--temperature` | Enable energy / thermal collection |
| `--perfetto` | Record a trace — see [docs/PerfettoGuide.md](docs/PerfettoGuide.md) |

## Setup

```bash
python3 -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
```

Energy data from Electricity Maps is optional. If you want it, create a `.env`
at the repo root — it is gitignored and **must never be committed**:

```
ELECTRICITYMAPS_API_KEY=your_key_here
ELECTRICITYMAPS_ZONE=US-CAL-CISO
```

Without a key the harness falls back to heuristic energy estimation.

## Plotting

```bash
python3 tools/csv_plot.py                 # per-metric bar charts from results/csv
python3 tools/plot_benchmark_report.py    # full stress-ng + RAPL report
python3 tools/convert_pdfs.py [pdf_dir]   # rasterise PDF figures to PNG
python3 tools/rapl.py --help              # standalone RAPL sampler
```

## Output conventions

Both entry points write fresh run output to **`results/csv/raw/`**. Nothing reads
from there — the plotting tools read `results/csv/`.

**So after a run you must promote the data you trust:**

```bash
cp results/csv/raw/stress_ng_final.csv results/csv/
python3 tools/plot_benchmark_report.py
```

- `results/csv/` — curated, hand-checked result sets. These produced the current figures.
- `results/csv/raw/` — whatever the harness wrote last. Overwritten by later runs.
- `results/figures/` — generated charts; safe to delete and regenerate.
- `results/traces/` — Perfetto `.pftrace` recordings (~103 MB).
- `results/logs/` — raw workload stdout. Gitignored.
