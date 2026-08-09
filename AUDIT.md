# SchedBenchmarking harness — functional audit

Evidence levels: **[EXEC]** executed here · **[ARTIFACT]** cross-checked against committed CSV/trace output · **[READ]** code reading only (needs Linux to execute).

Platform note: the harness is Linux-only (`pwd`, `os.geteuid`, sysfs). I ran the pure-Python
layers on Windows by stubbing `pwd`/`geteuid` and injecting canned `stress-ng` / `sysbench` /
`wrk` / `perf stat` output into `subprocess.run`, so the real parsing and CSV code paths executed.
Everything requiring a kernel (sched_ext load, tracebox, RAPL sysfs, thermal) is **[READ]**.

**Scope:** `schedbench/` (the harness) and `tools/` (its documented entry points), per the README's
"the harness" / "side experiments" split. `experiments/` was not audited line by line — but the two
drivers there are close relatives of the harness and inherit its bugs: `experiments/ffmpeg/ffmpeg.py`
re-implements `scx_active_ops` / `confirm_scx_attached` / `unload_scheduler` and carries the H3
`pkill -f` bug at line 161, and `experiments/cpp-trial/main.cpp` is a C++ port of the same
heuristic "RAPL" model described in C3. `experiments/redis/redis.py` is independent.

---

## Critical — corrupts recorded data

### C1. Every stress-ng row is written to the CSV twice **[EXEC]**
`benchmarks/stress_ng.py:124` calls `append_fallback_write(self.csv_path, row)` *and* returns the
row; `main.py:188` then calls `benchmark_obj.write_row(row)` on the same path. No other suite
self-writes. Executed: one `run()` + the `write_row()` main performs → 2 data rows in the CSV.
Committed `results/csv/stress_ng_final.csv` has exactly 1 row per (sched, bench, trial) **[ARTIFACT]**,
so this is a regression introduced after that data was collected.
*Fix: drop the `append_fallback_write` call, or have `run()` not return the row.*

### C2. RAPL/energy is computed from the wrong column for stress-ng **[EXEC]**
`main.py:193` `runtime_s = row[3]`. Column 3 per suite:

| suite | `row[3]` | correct? |
|---|---|---|
| npb | `time_seconds` | yes |
| sysbench | `total_time` | yes |
| stress_ng | **`bogo_ops`** | **no** |
| wrk | `duration` | (skipped — `suite != "wrk"` guard) |

With the sample run, `bogo_ops = 664133` is fed in as seconds instead of `real_time = 120.0`:
`package_j` goes 8100 → 44,828,977 (**5534×**), and `package_kwh`, `estimated_co2_g`,
`estimated_cost` all scale with it. stress-ng is the suite the report tool
(`plot_benchmark_report.py`) is built around.
*Fix: index by header name, not position.*

### C3. "RAPL" energy is not measured — it is a closed-form function of runtime **[EXEC][ARTIFACT]**
`monitoring/rapl.py` never opens `/sys/class/powercap/intel-rapl/*`. It calls
`energy.estimate_energy_metrics()`, which is:

```
power_w  = 45.0 * workload_factor[benchmark] * min(1 + workers/8, 1.6)
package_j = power_w * runtime_s ;  core_j = 0.7*package_j ;  dram_j = 0.2*package_j
```

Scheduler is **not an input**. Two schedulers with the same runtime get byte-identical energy,
carbon and cost. Confirmed against the committed data: every `stress_ng/cpu` row in
`results/csv/rapl.csv` has `power_w = 67.5` = `45 * 1.0 * 1.5` exactly **[ARTIFACT]**.
`core_j`/`dram_j` are likewise just 0.7× and 0.2× of `package_j` in every row.

This makes the energy comparison between schedulers a rescaling of runtime, and the docs
oversell it: `README.md:8` claims the harness "collects … RAPL energy", and
`docs/schedbench.md` says `append_rapl_metrics()` gives "carbon and cost from RAPL counters".
Only `energy.py`'s own docstring is honest ("heuristic power models").

There is **no RAPL counter read anywhere in the repository** — `grep -rl 'powercap|energy_uj|energy-pkg'`
over all `.py` and `.cpp` returns nothing **[EXEC]**. The standalone sampler `tools/rapl.py`
(a documented entry point, `README.md:82`) is a 406-line copy of the *same* heuristic
(`tools/rapl.py:101 estimate_energy_metrics`), and its `--allow-missing-energy` flag —
advertised as "when energy counters are missing, write zeros instead of failing" — is parsed
and never referenced again (`grep -c allow_missing_energy` → 1 occurrence, the `add_argument`
itself) **[EXEC]**. `experiments/cpp-trial/main.cpp` is the same design, down to
`(void)allow_missing_energy;` at line 670.

Also uncovered: `--rapl power` (`rapl.py:122-147`) **[EXEC]** — the row width is correct
(9 fields + `[""]*19` = 28 = `len(RAPL_CSV_COLUMNS)`), but in this mode the *entire* output
reduces to `power_w`, which takes exactly four values keyed on the benchmark name and nothing
else: `cpu 67.5 · vm 60.75 · io 50.625 · matrix 81.0`, identical for every scheduler and every
runtime.

*Fix: either read the powercap counters (`/sys/class/powercap/intel-rapl:*/energy_uj`, with
`max_energy_range_uj` wraparound handling) or `perf stat -e power/energy-pkg/`; or rename the
column set and correct the docs.*

### C4. `--perfetto` traces only the first 10 s of a run **[READ][ARTIFACT]**
`config.pbtx` ends with `duration_ms: 10000`, while `run.sh` records a 10-trial × 120 s
(=1200 s) stress-ng run. tracebox stops on its own after 10 s; the harness keeps running and
sends SIGINT to an already-finished recorder. Corroborated by trace sizes: the committed
`.pftrace` files are ~0.8–1.6 MB (io: 8–14 MB), all under the 20 MB `DISCARD` buffer —
i.e. ~10 s of sched events, not 20 minutes **[ARTIFACT]**.
*Fix: set `duration_ms` to cover `trials × timeout`, or drop it and rely on the SIGINT stop.*

---

## High — wrong values, silent

### H1. `wrk` latency and transfer drop their units **[EXEC]**
`benchmarks/wrk.py:85` `re.search(r"Latency\s+([\d.]+)")` into a column named `latency_ms`.
Executed against wrk output in three unit regimes:

| wrk prints | stored as `latency_ms` | true ms |
|---|---|---|
| `1.79ms` | 1.79 | 1.79 ✅ |
| `1.20s`  | **1.2** | 1200 ❌ |
| `950.00us` | **950.0** | 0.95 ❌ |

wrk auto-scales the unit, so a slow run silently reports ~1000× *better* latency than a fast one.
Same bug on `Transfer/sec` (`87.78MB` and `1.02GB` both stored bare).
*Fix: capture the unit suffix and normalise.*

### H2. `-b` without `-S` runs a benchmark against every suite **[EXEC]**
`main.py:252-255`: `suite_map` falls back to all suites but `bench_list` is `[args.benchmark]`.
`-b cpu` alone produces `npb cpu` and `wrk cpu`, neither of which exists. There is also no
membership check at all, so `-S npb -b nonsense` is attempted.
*Fix: intersect `[args.benchmark]` with the suite's list; error on an empty intersection.
Also validate `-s` against `SCHEDULERS` — `-s typo` currently runs `sudo typo`.*

### H3. `unload_scheduler` can `pkill` the harness itself **[EXEC (string match)][READ (kill)]**
`scheduler.py:100` `subprocess.run(["sudo","pkill","-f", os.path.basename(sched)])`.
`pkill -f` matches the full command line, and in single-scheduler mode the harness's own argv is
`python3 -m schedbench.main -s scx_rusty …` — it contains the pattern, as does any wrapper
process launched with the same argv. Sweep mode (no `-s`) does not trip this, and neither does
`run.sh`, which uses `-s EEVDF` — `main.py:246` skips `load_scheduler` for EEVDF, so `sched_proc`
stays `None` and `unload_scheduler` is never called at all.
Also `proc.wait()` on the next line has no timeout, so a missed `pkill` hangs forever.
*Fix: `pkill -x`, as `experiments/ffmpeg/ffmpeg.py:91` already does
(`subprocess.run(["sudo","pkill","-x",sched])`) — though that same file reverts to the unsafe
`pkill -f os.path.basename(sched)` at line 161. Or simply `proc.terminate()` +
`proc.wait(timeout=…)`.*

### H4. `sysbench memory` produces no data **[ARTIFACT][READ]**
`results/csv/sysbench.csv` contains `cpu` (70), `threads` (70) and `mutex` (70) rows and **zero
`memory` rows**, despite `memory` being in `BENCHMARKS["sysbench"]` **[EXEC on artifact]**.
The likely cause is `benchmarks/sysbench.py:71`, which emits `--memory-access_mode=` with an
underscore where sysbench's option is spelled `--memory-access-mode` (I can't run sysbench here to
confirm the exact spelling it accepts). If sysbench rejects the underscore form, the run fails,
the `total time:` regex misses, and `run()` returns `None` — no row, no error.

Independently of the spelling: **`sysbench.py` never checks `result.returncode`** (contrast
`stress_ng.py:79`), so *any* sysbench failure is indistinguishable from a parse miss and is
reported only as "Could not parse sysbench results."
`SysbenchOptions.memory_block_size` is never used, and the whole `fileio` branch (lines 84-98,
plus 13 `file_*` options) is dead — `"fileio"` is not in `BENCHMARKS["sysbench"]`.

### H5. `-P sched` throws away its only useful metric and poisons `npb.csv` **[READ]**
Two separate problems in the same flag:

1. `_parse_perf_sched_latency()` returns `avg_delay_ms` / `max_delay_ms` — run-queue latency, the
   one metric that actually discriminates schedulers — and `npb.py` uses them **only to build the
   `extra` string it prints to the console** (lines 154-158). `NPBBenchmark.get_headers()` has no
   delay columns, so nothing from `-P sched` reaches any CSV. The parser itself works **[EXEC]**;
   its output is simply discarded.
2. The `sched` branch still parses `time_seconds` / `mops_total` out of the
   `perf sched record -a` run and writes them to `npb.csv` — numbers that
   `perf_integration.py:141` and `README.md:55` both explicitly call invalid ("inflates runtime;
   don't trust Mop/s"). The row carries **no marker** distinguishing it from a clean `-P off` row,
   and its perf-counter columns are blank, so it is indistinguishable from a plain run at analysis
   time. `-P all` avoids this by taking throughput from pass 1, but `-P sched` alone does not.

*Fix: add `avg_delay_ms`/`max_delay_ms` to the NPB header, and either skip the row or add a
`perf_mode` column in `sched` mode.*

### H6. `csv_plot.py` writes an all-zero chart over a good one **[EXEC]**
Output filename is `{benchmark}_{metric}.png` with no source-file component. Running it on
`stress_ng_final.csv` with the default metric list writes `all_estimated_co2_g.png` etc. — the
metric doesn't exist there, so `averages` is `{}` but `schedulers` is non-empty, so the
"No data found" guard at line 72 doesn't fire and a 43 KB chart of zeros is saved over the
one produced from `rapl.csv`. Verified: `get_avg_metrics(stress_ng_final.csv, "estimated_co2_g")`
returns `({}, 7 schedulers, …)`.
*Fix: bail when `averages` is empty; include the CSV stem in the filename.*

---

## Medium

### M1. `write_csv_row`'s header branch is dead under sudo **[EXEC]**
`utils.py:87` calls `_ensure_output_path`, which under `euid == 0` *creates* the file; line 88
then sees `exists == True` and skips the header write. Executed with `geteuid → 0`: file contains
`1,2,3` with no header row. (Non-root: header written correctly.) Harmless today because
`rapl.py` and `temperature.py` call `ensure_csv_file()` first, but the parameter is a trap.

### M2. `ensure_csv_file` re-labels old data on a header change **[EXEC]**
`utils.py:73-78` replaces row 0 with the new headers and keeps `rows[1:]` verbatim.
Executed: a 2-column file gains 3-column headers over unchanged 2-column data.
`Benchmark.ensure_csv()` passes `overwrite_if_mismatch=False`, so the suites are safe —
but `write_csv_row`'s and any direct caller's path is not. *Fix: rotate the file instead.*

### M3. A single NPB verification failure aborts the whole sweep **[READ]**
`benchmarks/npb.py:125` raises `RuntimeError`. It is not caught anywhere between there and
`main()`, so one bad trial on scheduler #2 kills schedulers #3–7. The `finally` blocks do unload
the scheduler and stop the temperature thread correctly, so the machine is left clean —
only the remaining data is lost. *Fix: log and `return None` like the other parse failures.*

### M4. `--perfetto` blocks after each benchmark **[READ]**
`tracing.py:145-149` enters `while True: time.sleep(1)` waiting for Ctrl+C after serving the UI.
In a sweep this means the run stalls at the first benchmark until a human interrupts it, once per
(scheduler × suite × benchmark). `--perfetto-no-open-browser` avoids it (returns at line 128).
`launch_perfetto_ui` also does `os.chdir(trace_dir)` (line 175), permanently changing process CWD.

### M5. Temperature output is one row per benchmark, and `trial` holds the trial *count* **[READ][ARTIFACT]**
`temperature.py:68` writes `trials` into the column headed `trial`. The monitor is started once per
(sched, suite, benchmark) in `main.py:165`, so min/max/avg span all trials, not one.
`results/csv/raw/schedbench_temperature.csv` shows `trial = 10` for every row **[ARTIFACT]**.
The sensor is also hardcoded to `thermal_zone1`, which is not the package sensor on all machines;
if it's missing the monitor returns `None` and the run proceeds with no thermal data and no error.

### M6. `--timeout` only affects stress-ng **[READ]**
`main.py` passes `timeout_seconds` to every suite, but `sysbench` uses `SysbenchOptions.time = 90`
and `wrk` uses `WrkOptions.duration = "90"`, both ignoring the kwarg. `README.md:54` documents
`--timeout` as "Workload duration in seconds" without qualification. Same for `SysbenchOptions`
/ `WrkOptions` generally — nothing on the CLI can change threads, connections, or the wrk URL.

### M7. `sysbench` and `wrk` hardcode `sudo perf stat` and `shell=True` **[READ]**
`sysbench.py:59`, `wrk.py:63`. They ignore `PERF_BIN` and skip the `perf_available()` check that
`stress_ng.py` and `npb.py` perform, so on a box without perf these two suites fail where the
others degrade gracefully. `benchmark_name` is interpolated into a shell string unvalidated.

### M8. Two generation sources never make it into the CSV **[ARTIFACT][READ]**
`energy.py:83-95` extracts eleven sources by bare key name. Two of them go nowhere:

- **`battery`** — `battery_pct` is **empty in every row** of `results/csv/rapl.csv` while all ten
  siblings are populated **[EXEC on artifact]**, so the bare key `battery` never resolves against
  the Electricity Maps response. The arithmetic confirms it: for the first row,
  `51.953 + 3.954 + 5.337 + 0.959 + 1.971 = 64.173`, exactly the recorded
  `renewable_percentage` — storage is silently absent from the renewables total that
  `energy.py:182` claims to include.
- **`oil`** — extracted and folded into `fossil_percentage` (line 185), but has no entry in
  `RAPL_CSV_COLUMNS`, unlike all ten other sources. It contributes to a total that can't be
  reconciled from the recorded columns.

Also: if the API is reachable but returns nothing parseable, `renewable_percentage` /
`fossil_percentage` come out as `0.0` rather than blank (sums of `or 0`), indistinguishable from a
real zero. Prices are labelled `eur_per_mwh` but the default zone is `US-CAL-CISO`, with a
hardcoded fallback of 72.

---

## Low / cosmetic

- **README `csv_plot.py` invocation is wrong [EXEC].** `README.md:79` shows
  `python3 tools/csv_plot.py` with no argument; `file` is a required positional →
  `error: the following arguments are required: file`. Correct form:
  `python3 tools/csv_plot.py results/csv/rapl.csv`.
- **`plot_benchmark_report.py` `latency_proxy_ms` is `real_time*1000/bogo_ops`** — a derived
  inverse-throughput number, not a measured latency. It is presented as latency in the generated
  report tables.
- **`docs/schedbench.md` lists `ensure_output_path()`**; the function is `_ensure_output_path()`.
- **`monitoring/rapl.py:20 run_command_directly()` is dead code** (exported in `__init__`, never called).
  `print_summary()`'s `metrics` parameter is unused.
- **`confirm_scx_attached` burns the full 15 s** when sysfs is unreadable (polls to the deadline
  before returning `None`), added to every non-EEVDF scheduler load.
- **Committed data gaps [ARTIFACT]:** `stress_ng_final.csv` has 25 of 28 (scheduler × benchmark)
  combinations — missing `scx_bpfland/vm`, `scx_bpfland/matrix`, `scx_rusty/cpu`.
  `sysbench.csv` and `wrk.csv` use `trial = 0`, which the current `range(1, trials+1)` loop cannot
  produce; `results/csv/raw/` filenames (`schedbench_npb.csv`) don't match what the code writes
  (`npb.csv`). All three indicate the committed results predate the current code.

---

## Verified working

- `parse_perf_stats()` on a full default-event `perf stat` block — all 10 fields exact **[EXEC]**;
  degrades to 0 on `<not counted>` / `<not supported>` as documented **[EXEC]**;
  thousands separators stripped correctly.
- `_parse_perf_sched_latency()` — count-weighted avg delay and max delay across task rows **[EXEC]**
  (the parser is correct; its output is discarded — see H5).
- stress-ng `metrc:` regex — correct on both the classic 6-column layout and the newer layout with
  the extra "CPU used per instance" / "RSS Max" columns **[EXEC]**.
- sysbench parsing — `total_time`, `total_events`, min/avg/max/p95/sum latency, events and
  execution-time avg/stddev, all exact; `avg:` correctly binds to the Latency block, not
  Threads-fairness **[EXEC]**.
- NPB path resolution, `nprocs` inference from a `bt.A.4`-style name, missing-binary guard, the
  `perf_available()` downgrade, and the `perf_mode` fan-out mechanics (`stat` / `sched` / `all`
  two-pass) **[READ]** — the dispatch is correct; what it does with the result is H5.
- `--rapl power` mode writes a correctly-shaped 28-column row **[EXEC]**.
- `-P` / `--rapl` argparse constraints (`choices`, `nargs="?"` with `const="full"`) **[EXEC]**.
- Row schemas match the committed CSV headers exactly for all four suites **[ARTIFACT]**.
- `load_env_file()`, `ensure_directories()`, `safe_write_file()` / `append_fallback_write()`
  fallback-to-`/tmp` logic **[READ]**.
- `load_scheduler` correctly treats "sysfs unreadable" (`None`) differently from
  "wrong scheduler active" (`False`) and only skips on the latter **[READ]**.
- Both plotting tools run end-to-end against the committed CSVs and emit figures + markdown
  tables **[EXEC]**.
- Every `.py` in the repo compiles under Python 3.12 **[EXEC]**.

---

## Side effect of this audit

Running `tools/plot_benchmark_report.py` regenerated `results/figures/benchmark_report/`
and `results/reports/` in the repo. Per `README.md:99` figures are "safe to delete and
regenerate", and `results/reports/` is gitignored. Everything else I wrote went to scratchpad.
