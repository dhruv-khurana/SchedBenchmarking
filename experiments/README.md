# Experiments

Self-contained side experiments. Each directory owns its own inputs, results and
plotting scripts, and **is meant to be run from inside its own directory** — the
scripts use paths relative to the current working directory:

```bash
cd experiments/doom && python3 plot_fps.py
```

These are deliberately *not* wired into `results/` or the main harness; they are
one-off studies kept for reference.

| Directory | What it is |
|---|---|
| `doom/` | Doom frame-rate comparison across schedulers. Per-scheduler MangoHud CSVs (`eevdf.csv`, `lavd.csv`, …), `fps_stats.py` to append a summary row to `results.csv`, `plot_fps.py` to chart it. |
| `ffmpeg/` | Video transcode workload. `ffmpeg.py` drives the encode; inputs are `data/sample-20s.mp4` and `data/sample-2min.mp4` at the repo root. |
| `redis/` | redis-benchmark driver (`redis.py`) with captured output and results. |
| `cpp-trial/` | C++ prototype for reading RAPL counters directly — `main.cpp`, the compiled `rapl_cpp`, and a plotting script for its CSV. |
| `pico-cluster/` | Results only, from a run on a separate Raspberry Pi cluster. The driver script that produced these was a diverged copy of the main harness and has been removed; reproduce with `schedbench` instead. |
| `grafana-dashboard/` | Docker Compose stack (Prometheus, Grafana, process-exporter, and a custom carbon exporter) for live monitoring. See its own README. |

## Note on `pico-cluster/`

The driver script here was a diverged copy of the main harness and has been
removed. If you reproduce that run, note it differed in two ways:

1. It included `memory` in the sysbench benchmark list (`schedbench/config.py`
   lists `memory` in the sysbench suite).
2. It read the Electricity Maps API key from a hard-coded constant rather than
   from the environment. Use a `.env` at the repo root instead.
