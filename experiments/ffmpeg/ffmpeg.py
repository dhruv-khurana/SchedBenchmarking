#!/usr/bin/env python3
"""Benchmark FFmpeg encoding across schedulers with perf stat and CSV logging."""

import argparse
import csv
import os
import re
import shutil
import subprocess
import sys
import time
from pathlib import Path
from typing import List, Optional

SCHEDULERS = [
    "EEVDF",
    "scx_bpfland",
    "scx_rlfifo",
    "scx_flow",
    "scx_lavd",
    "scx_rusty",
    "scx_simple",
]
CSV_FILE = "ffmpeg.csv"
DEFAULT_PRESET = "veryslow"
DEFAULT_CRF = 23
DEFAULT_THREADS = 4
DEFAULT_TIMEOUT = 600
DEFAULT_TRIALS = 3
DEFAULT_PERFETTO_HOST = "127.0.0.1"
DEFAULT_PERFETTO_PORT = 9010
SCHED_ATTACH_WAIT = 3
SCHED_SETTLE_WAIT = 2
SCX_VERIFY_TIMEOUT = 15
VERIFY_SCX_VIA_SYSFS = True
SCX_OPS_PATH = "/sys/kernel/sched_ext/root/ops"


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Benchmark FFmpeg encoding across schedulers")
    parser.add_argument("-i", "--input", dest="input_video", required=True, help="Input video path")
    parser.add_argument("-o", "--output", dest="output_video", default="output.mp4", help="Output video path")
    parser.add_argument("--preset", default=DEFAULT_PRESET, help="FFmpeg preset")
    parser.add_argument("--crf", type=int, default=DEFAULT_CRF, help="FFmpeg CRF")
    parser.add_argument("--threads", type=int, default=DEFAULT_THREADS, help="FFmpeg thread count")
    parser.add_argument("--timeout", type=int, default=DEFAULT_TIMEOUT, help="Per-trial timeout in seconds")
    parser.add_argument("--trials", type=int, default=DEFAULT_TRIALS, help="Number of trials per scheduler")
    parser.add_argument("--duration", type=int, default=None, help="FFmpeg output duration in seconds")
    parser.add_argument("--overwrite", action="store_true", help="Overwrite the output file if it exists")
    parser.add_argument("--perfetto", action="store_true", help="Request Perfetto tracing")
    parser.add_argument("--perfetto-host", default=DEFAULT_PERFETTO_HOST, help="Perfetto host")
    parser.add_argument("--perfetto-port", type=int, default=DEFAULT_PERFETTO_PORT, help="Perfetto port")
    parser.add_argument("--output-csv", default=CSV_FILE, help="CSV output file")
    parser.add_argument("--scheduler", dest="scheduler", default=None, help="Single scheduler to benchmark")
    parser.add_argument("--schedulers", nargs="+", default=None, help="Schedulers to benchmark")
    args = parser.parse_args()
    if args.scheduler:
        args.schedulers = [args.scheduler]
    elif args.schedulers is None:
        args.schedulers = SCHEDULERS
    return args


def check_environment(args: argparse.Namespace) -> None:
    missing: List[str] = []
    if shutil.which("ffmpeg") is None:
        missing.append("ffmpeg")
    if shutil.which("perf") is None:
        missing.append("perf")
    if not os.path.isfile(args.input_video):
        missing.append(f"input video: {args.input_video}")

    output_dir = str(Path(args.output_video).parent or ".")
    if not os.path.isdir(output_dir):
        try:
            os.makedirs(output_dir, exist_ok=True)
        except OSError as exc:
            missing.append(f"output directory: {output_dir} ({exc})")
    if not os.access(output_dir, os.W_OK):
        missing.append(f"write permission for output directory: {output_dir}")

    if missing:
        raise RuntimeError("Environment check failed: " + ", ".join(missing))


def stop_any_running_scheduler() -> None:
    """Best-effort cleanup of any previously launched scheduler process."""
    scheduler_names = ["scx_simple", "scx_bpfland", "scx_rlfifo", "scx_flow", "scx_lavd", "scx_rusty"]
    for sched in scheduler_names:
        try:
            subprocess.run(["sudo", "pkill", "-x", sched], check=False)
        except OSError:
            pass
    time.sleep(SCHED_SETTLE_WAIT)


def ensure_csv(path: str) -> None:
    csv_path = Path(path)
    csv_path.parent.mkdir(parents=True, exist_ok=True)
    if csv_path.exists():
        return

    header = [
        "scheduler",
        "trial",
        "preset",
        "crf",
        "threads",
        "elapsed",
        "task_clock",
        "cycles",
        "instructions",
        "ipc",
        "context_switches",
        "cpu_migrations",
        "page_faults",
        "cache_misses",
        "cache_references",
        "branch_misses",
        "branches",
        "status",
        "error",
    ]
    with csv_path.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.writer(handle)
        writer.writerow(header)


def scx_active_ops() -> Optional[str]:
    """Active sched_ext scheduler name from sysfs, or None if it cannot be read."""
    try:
        with open(SCX_OPS_PATH, encoding="utf-8") as handle:
            name = handle.read().strip()
            return name or None
    except OSError:
        return None


def confirm_scx_attached(sched: str) -> Optional[bool]:
    """Best-effort confirmation that the scheduler became the active one."""
    if not VERIFY_SCX_VIA_SYSFS:
        return None
    stem = sched.replace("scx_", "")
    deadline = time.time() + SCX_VERIFY_TIMEOUT
    saw_sysfs = False
    while time.time() < deadline:
        ops = scx_active_ops()
        if ops is not None:
            saw_sysfs = True
            if stem in ops:
                return True
        time.sleep(0.5)
    return False if saw_sysfs else None


def unload_scheduler(sched: str, sched_proc: Optional[subprocess.Popen]) -> None:
    """Kill the scheduler and wait for the kernel to fully detach."""
    if sched_proc is None:
        return
    try:
        subprocess.run(["sudo", "pkill", "-f", os.path.basename(sched)], check=False)
        sched_proc.wait(timeout=10)
    except subprocess.TimeoutExpired:
        sched_proc.kill()
        sched_proc.wait(timeout=10)
    finally:
        time.sleep(SCHED_SETTLE_WAIT)


def switch_scheduler(name: str) -> tuple[bool, Optional[subprocess.Popen]]:
    """Switch to the requested scheduler using the same approach as schedbench."""
    if name == "EEVDF":
        return True, None

    sched_proc = subprocess.Popen(["sudo", name])
    time.sleep(SCHED_ATTACH_WAIT)

    if sched_proc.poll() is not None:
        print(f"!! {name} exited immediately (PATH? sudo? EBUSY?) — skipping")
        return False, None

    confirmed = confirm_scx_attached(name)
    if confirmed is False:
        print(f"!! {name} did not become active (sysfs shows: {scx_active_ops()}) — skipping to avoid mislabeled data")
        unload_scheduler(name, sched_proc)
        return False, None
    if confirmed is True:
        print(f">> {name} confirmed active ({scx_active_ops()})")
    else:
        print(f">> {name} launched; sysfs verification unavailable, proceeding")
    return True, sched_proc


def build_ffmpeg_command(input_video: str, output_video: str, preset: str, crf: int, threads: int, duration: Optional[int] = None) -> List[str]:
    cmd = [
        "ffmpeg",
        "-y",
        "-loglevel",
        "error",
        "-i",
        input_video,
        "-c:v",
        "libx264",
        "-preset",
        preset,
        "-crf",
        str(crf),
        "-threads",
        str(threads),
        "-c:a",
        "copy",
    ]
    if duration is not None:
        cmd.extend(["-t", str(duration)])
    cmd.append(output_video)
    return cmd


def parse_perf_stats(output: str) -> dict:
    text = output or ""

    def find_int(pattern: str, default: int = 0) -> int:
        match = re.search(pattern, text, re.IGNORECASE)
        if match:
            return int(match.group(1).replace(",", ""))
        return default

    def find_float(pattern: str, default: float = 0.0) -> float:
        match = re.search(pattern, text, re.IGNORECASE)
        if match:
            return float(match.group(1).replace(",", ""))
        return default

    task_clock = 0.0
    task_clock_match = re.search(r"([0-9.,]+)\s*(msec|ms|sec|s)?\s+task-clock", text, re.IGNORECASE)
    if task_clock_match:
        value = float(task_clock_match.group(1).replace(",", ""))
        unit = (task_clock_match.group(2) or "").lower()
        if unit in {"sec", "s"}:
            task_clock = value * 1000.0
        else:
            task_clock = value

    elapsed_seconds = 0.0
    elapsed_match = re.search(r"([0-9.,]+)\s*seconds?\s+time\s+elapsed", text, re.IGNORECASE)
    if elapsed_match:
        elapsed_seconds = float(elapsed_match.group(1).replace(",", ""))

    return {
        "task_clock": task_clock,
        "cycles": find_int(r"([0-9,]+)\s+cpu-cycles", 0),
        "instructions": find_int(r"([0-9,]+)\s+instructions", 0),
        "branches": find_int(r"([0-9,]+)\s+branches", 0),
        "branch_misses": find_int(r"([0-9,]+)\s+branch-misses", 0),
        "cache_references": find_int(r"([0-9,]+)\s+cache-references", 0),
        "cache_misses": find_int(r"([0-9,]+)\s+cache-misses", 0),
        "context_switches": find_int(r"([0-9,]+)\s+context-switches", 0),
        "cpu_migrations": find_int(r"([0-9,]+)\s+cpu-migrations", 0),
        "page_faults": find_int(r"([0-9,]+)\s+page-faults", 0),
        "seconds_elapsed": elapsed_seconds,
    }


def compute_derived_metrics(stats: dict) -> dict:
    cycles = stats.get("cycles", 0) or 0
    instructions = stats.get("instructions", 0) or 0
    branches = stats.get("branches", 0) or 0
    branch_misses = stats.get("branch_misses", 0) or 0
    cache_references = stats.get("cache_references", 0) or 0
    cache_misses = stats.get("cache_misses", 0) or 0
    context_switches = stats.get("context_switches", 0) or 0
    cpu_migrations = stats.get("cpu_migrations", 0) or 0
    elapsed = stats.get("seconds_elapsed", 0.0) or 0.0
    return {
        "ipc": (instructions / cycles) if cycles else 0.0,
        "branch_miss_pct": (branch_misses / branches * 100.0) if branches else 0.0,
        "cache_miss_pct": (cache_misses / cache_references * 100.0) if cache_references else 0.0,
        "context_switches_per_sec": (context_switches / elapsed) if elapsed else 0.0,
        "cpu_migrations_per_sec": (cpu_migrations / elapsed) if elapsed else 0.0,
    }


def append_csv_row(path: str, row: list) -> None:
    with open(path, "a", newline="", encoding="utf-8") as handle:
        writer = csv.writer(handle)
        writer.writerow(row)


def run_trial(args: argparse.Namespace, scheduler: str, trial: int, output_csv: str) -> None:
    output_video = args.output_video
    if args.overwrite or os.path.exists(output_video):
        try:
            os.remove(output_video)
        except FileNotFoundError:
            pass

    cmd = build_ffmpeg_command(args.input_video, output_video, args.preset, args.crf, args.threads, duration=args.duration)
    perf_cmd = ["perf", "stat", "--", *cmd]

    print("=" * 38)
    print(f"Scheduler: {scheduler}")
    print(f"Trial: {trial} / {args.trials}")
    print("Encoding...")

    start = time.perf_counter()
    try:
        completed = subprocess.run(perf_cmd, capture_output=True, text=True, timeout=args.timeout, check=False)
        elapsed = time.perf_counter() - start
        combined_output = (completed.stdout or "") + "\n" + (completed.stderr or "")
        stats = parse_perf_stats(combined_output)
        derived = compute_derived_metrics(stats)
        status = "success" if completed.returncode == 0 else "failure"
        error = ""
        if completed.returncode != 0:
            error = (completed.stderr or completed.stdout or "ffmpeg failed").strip().splitlines()[-1]
    except subprocess.TimeoutExpired as exc:
        elapsed = time.perf_counter() - start
        stats = {
            "task_clock": 0.0,
            "cycles": 0,
            "instructions": 0,
            "branches": 0,
            "branch_misses": 0,
            "cache_references": 0,
            "cache_misses": 0,
            "context_switches": 0,
            "cpu_migrations": 0,
            "page_faults": 0,
            "seconds_elapsed": 0.0,
        }
        derived = compute_derived_metrics(stats)
        status = "failure"
        error = f"timeout after {args.timeout}s"
        print(error, file=sys.stderr)
    except Exception as exc:  # pragma: no cover - defensive path
        elapsed = time.perf_counter() - start
        stats = {
            "task_clock": 0.0,
            "cycles": 0,
            "instructions": 0,
            "branches": 0,
            "branch_misses": 0,
            "cache_references": 0,
            "cache_misses": 0,
            "context_switches": 0,
            "cpu_migrations": 0,
            "page_faults": 0,
            "seconds_elapsed": 0.0,
        }
        derived = compute_derived_metrics(stats)
        status = "failure"
        error = str(exc)
        print(error, file=sys.stderr)

    row = [
        scheduler,
        trial,
        args.preset,
        args.crf,
        args.threads,
        round(elapsed, 6),
        round(stats["task_clock"], 6),
        stats["cycles"],
        stats["instructions"],
        round(derived["ipc"], 6),
        stats["context_switches"],
        stats["cpu_migrations"],
        stats["page_faults"],
        stats["cache_misses"],
        stats["cache_references"],
        stats["branch_misses"],
        stats["branches"],
        status,
        error,
    ]
    append_csv_row(output_csv, row)
    print(f"Completed in {elapsed:.2f} sec")
    print("Saving CSV...")


def main() -> int:
    args = parse_args()
    try:
        check_environment(args)
    except RuntimeError as exc:
        print(str(exc), file=sys.stderr)
        return 2

    ensure_csv(args.output_csv)
    print(f"Writing results to {args.output_csv}")
    stop_any_running_scheduler()

    for scheduler in args.schedulers:
        print(f"Switching scheduler to {scheduler}")
        active_sched_proc: Optional[subprocess.Popen] = None
        if scheduler == "EEVDF":
            print("Using the default kernel scheduler (EEVDF).")
        else:
            switched, active_sched_proc = switch_scheduler(scheduler)
            if not switched:
                print(
                    f"Scheduler switch to {scheduler} could not be confirmed on this kernel; "
                    "the benchmark will continue using the currently active scheduler.",
                    file=sys.stderr,
                )
                print("Continuing with the current scheduler.")
                continue
            print(f"Scheduler switch to {scheduler} requested successfully.")

        time.sleep(3)
        for trial in range(1, args.trials + 1):
            try:
                run_trial(args, scheduler, trial, args.output_csv)
            except Exception as exc:  # pragma: no cover - defensive path
                print(f"Trial failed for {scheduler}: {exc}", file=sys.stderr)
                append_csv_row(
                    args.output_csv,
                    [
                        scheduler,
                        trial,
                        args.preset,
                        args.crf,
                        args.threads,
                        0.0,
                        0.0,
                        0,
                        0,
                        0.0,
                        0,
                        0,
                        0,
                        0,
                        0,
                        0,
                        0,
                        0,
                        "failure",
                        str(exc),
                    ],
                )

        if scheduler != "EEVDF":
            unload_scheduler(scheduler, active_sched_proc)
            time.sleep(2)

    print("Benchmark complete.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
