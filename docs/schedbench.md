# `schedbench` — modular harness

The benchmarking harness. Originally a single ~1800-line script; now split into
modules so individual pieces can be changed or tested on their own.

Run it from the repo root:

```bash
python3 -m schedbench.main -S npb -s EEVDF -b bt -t 1
```

## Layout

```
schedbench/
├── __init__.py
├── main.py                  # CLI entry point and orchestration
├── config.py                # Paths, constants, dataclasses
├── utils.py                 # File I/O and CSV helpers
├── perf_integration.py      # perf stat parsing and command wrapping
├── scheduler.py             # sched_ext load / verify / unload
├── tracing.py               # Perfetto recording and UI serving
├── benchmarks/
│   ├── base.py              # Abstract Benchmark base class
│   ├── npb.py               # NAS Parallel Benchmarks (NPB-MPI)
│   ├── stress_ng.py
│   ├── sysbench.py
│   └── wrk.py               # wrk against a local nginx
└── monitoring/
    ├── temperature.py       # CPU temperature sampling
    ├── rapl.py              # RAPL energy metrics and CSV logging
    └── energy.py            # Electricity Maps API and energy estimation
```

## Paths

`config.py` resolves everything relative to the repo root:

| Constant | Location |
|---|---|
| `CSV_PATH` | `results/csv/raw/` |
| `LOGPATH` | `results/logs/` |
| `TRACE_PATH` | `results/traces/` |
| `NPB_BIN_DIR` | `npb-bin/` |
| `TRACEBOX_PATH`, `PERFETTO_CONFIG` | `tracebox`, `config.pbtx` at the repo root |
| `ENV_PATH` | `.env` at the repo root |

## Usage

```bash
# Sweep every scheduler and suite
python3 -m schedbench.main

# One suite, one scheduler
python3 -m schedbench.main -S npb -s EEVDF
python3 -m schedbench.main -S stress_ng -b cpu -s scx_rusty -t 5

# perf profiling (NPB only)
python3 -m schedbench.main -S npb -P stat   # cheap; throughput still valid
python3 -m schedbench.main -S npb -P sched  # expensive; throughput NOT valid
python3 -m schedbench.main -S npb -P all    # both, in separate runs

# Energy and temperature
python3 -m schedbench.main --rapl --temperature

# Perfetto tracing (see docs/PerfettoGuide.md)
python3 -m schedbench.main --perfetto
python3 -m schedbench.main --perfetto --perfetto-no-open-browser
```

## Module reference

### `config.py`
Paths, the `BENCHMARKS` and `SCHEDULERS` tables, NPB/perf/sched_ext parameters,
the `SysbenchOptions` and `WrkOptions` dataclasses, and CSV column schemas.

### `utils.py`
- `ensure_output_path()` — create directories and set ownership
- `load_env_file()` — read `.env`
- `ensure_csv_file()` / `write_csv_row()` — CSV creation and append
- `append_fallback_write()` / `safe_write_file()` — fall back to `/tmp` on permission errors

### `perf_integration.py`
- `perf_available()`
- `parse_perf_stats(shell_output)` — extract counters from `perf stat` output
- `run_with_perf_stat(cmd)` — low-overhead counter collection
- `run_with_perf_sched(cmd, label, trial)` — latency only; high overhead

### `scheduler.py`
- `scx_active_ops()` — read the active scheduler from sysfs
- `confirm_scx_attached(sched)` — verify the scheduler attached
- `load_scheduler(sched)` / `unload_scheduler(sched, proc)`

### `benchmarks/`
`base.Benchmark` is abstract; subclasses implement `get_headers()` and `run()`.
`npb.py` parses time / Mop/s / verification, `stress_ng.py` parses bogo ops,
`sysbench.py` parses latency percentiles and event counts, `wrk.py` parses
requests/sec and latency (needs nginx on localhost).

### `monitoring/`
- `temperature.start_temperature_monitor()` — background thread reading
  `/sys/class/thermal/thermal_zone1/temp`; reports min/max/avg
- `energy.estimate_energy_metrics()`, `convert_joules_to_kwh()`,
  `get_electricity_maps_data()` — heuristic power model plus grid data with fallback
- `rapl.append_rapl_metrics()`, `rapl.print_summary()` — carbon and cost from RAPL counters

### `tracing.py`
- `run_perfetto_trace()` — wrap a benchmark in a `tracebox` recording
- `launch_perfetto_ui()` — serve the trace locally or over an SSH tunnel

### `main.py`
- `build_arg_parser()`, `run_benchmark()`, `main()` — loops over schedulers,
  suites and benchmarks and dispatches runs.

## Adding a benchmark

1. Create `schedbench/benchmarks/mybench.py` subclassing `Benchmark`, implementing
   `get_headers()` and `run()`.
2. Export it from `schedbench/benchmarks/__init__.py`.
3. Add the suite to `BENCHMARKS` in `config.py`.
4. Register it in the `suite_classes` mapping in `main.py`.

Use relative imports inside the package (`from ..config import ...`) — absolute
`from config import ...` breaks `python -m schedbench.main`.

## Adding a metric

Add a collector under `monitoring/`, call it from `run_benchmark()` in `main.py`,
and extend the relevant CSV schema in `config.py`.
