"""
Perf stat integration: parsing, wrapping, and profile collection.
"""

import os
import re
import shutil
import subprocess
import tempfile
from typing import Dict, Optional, Tuple

from .config import PERF_BIN


def perf_available() -> bool:
    """Check if perf is available on PATH."""
    return shutil.which(PERF_BIN) is not None


def parse_perf_stats(shell_output: str) -> Tuple[float, ...]:
    """
    Parse the human-readable `perf stat` table (printed to stderr) using the
    DEFAULT event set. Each field falls back to 0 / 0.0 if perf didn't emit it
    (e.g. '<not counted>' or '<not supported>').
    Returns a 10-field tuple in CSV column order.
    """
    task_clock = (
        float(
            re.search(r"([\d.,]+)\s+msec task-clock", shell_output).group(1).replace(
                ",", ""
            )
        )
        if re.search(r"([\d.,]+)\s+msec task-clock", shell_output)
        else 0.0
    )
    context_switches = (
        int(
            re.search(r"([\d,]+)\s+context-switches", shell_output)
            .group(1)
            .replace(",", "")
        )
        if re.search(r"([\d,]+)\s+context-switches", shell_output)
        else 0
    )
    cpu_migrations = (
        int(
            re.search(r"([\d,]+)\s+cpu-migrations", shell_output)
            .group(1)
            .replace(",", "")
        )
        if re.search(r"([\d,]+)\s+cpu-migrations", shell_output)
        else 0
    )
    page_faults = (
        int(
            re.search(r"([\d,]+)\s+page-faults", shell_output)
            .group(1)
            .replace(",", "")
        )
        if re.search(r"([\d,]+)\s+page-faults", shell_output)
        else 0
    )
    cycles = (
        int(
            re.search(r"([\d,]+)\s+(?:cpu-)?cycles", shell_output)
            .group(1)
            .replace(",", "")
        )
        if re.search(r"([\d,]+)\s+(?:cpu-)?cycles", shell_output)
        else 0
    )
    instructions = (
        int(
            re.search(r"([\d,]+)\s+instructions", shell_output)
            .group(1)
            .replace(",", "")
        )
        if re.search(r"([\d,]+)\s+instructions", shell_output)
        else 0
    )
    branches = (
        int(
            re.search(r"([\d,]+)\s+branches", shell_output)
            .group(1)
            .replace(",", "")
        )
        if re.search(r"([\d,]+)\s+branches", shell_output)
        else 0
    )
    branch_misses = (
        int(
            re.search(r"([\d,]+)\s+branch-misses", shell_output)
            .group(1)
            .replace(",", "")
        )
        if re.search(r"([\d,]+)\s+branch-misses", shell_output)
        else 0
    )
    seconds_user = (
        float(re.search(r"([\d.]+)\s+seconds user", shell_output).group(1))
        if re.search(r"([\d.]+)\s+seconds user", shell_output)
        else 0.0
    )
    seconds_sys = (
        float(re.search(r"([\d.]+)\s+seconds sys", shell_output).group(1))
        if re.search(r"([\d.]+)\s+seconds sys", shell_output)
        else 0.0
    )
    return (
        task_clock,
        context_switches,
        cpu_migrations,
        page_faults,
        cycles,
        instructions,
        branches,
        branch_misses,
        seconds_user,
        seconds_sys,
    )


def run_with_perf_stat(cmd: list) -> Tuple[str, str, Tuple[float, ...]]:
    """
    Wrap a command with `perf stat` and return (stdout, stderr, perf_stats_tuple).
    Overhead is low, so metrics from the run are valid for throughput.
    """
    perf_cmd = [PERF_BIN, "stat", "--", *cmd]
    result = subprocess.run(perf_cmd, capture_output=True, text=True)
    npb_output = result.stdout
    perf_text = result.stderr
    stats = parse_perf_stats(perf_text)
    return npb_output, perf_text, stats


def run_with_perf_sched(
    cmd: list, label: str, trial: int
) -> Tuple[str, str, Dict[str, Optional[float]]]:
    """
    Wrap a command with `perf sched record -a`, then parse scheduling latency.
    WARNING: This has real overhead and inflates runtime; don't trust Mop/s.
    Returns (stdout, stderr + latency output, metrics_dict).
    """
    with tempfile.NamedTemporaryFile(
        prefix=f"sched_{label}_t{trial}_", suffix=".data", delete=False
    ) as tf:
        data_path = tf.name
    try:
        rec = subprocess.run(
            [PERF_BIN, "sched", "record", "-a", "-o", data_path, "--", *cmd],
            capture_output=True,
            text=True,
        )
        npb_output = rec.stdout

        lat = subprocess.run(
            [PERF_BIN, "sched", "latency", "-i", data_path],
            capture_output=True,
            text=True,
        )
        perf_text = (
            rec.stderr + "\n----- perf sched latency -----\n" + lat.stdout
        )
        metrics = _parse_perf_sched_latency(lat.stdout)
    finally:
        try:
            os.remove(data_path)
        except OSError:
            pass
    return npb_output, perf_text, metrics


def _parse_perf_sched_latency(text: str) -> Dict[str, Optional[float]]:
    """
    Extract avg/max scheduling delay (in ms) from `perf sched latency` output.
    Avg delay = time task was runnable but not running (run-queue latency).
    """
    row = re.compile(
        r"\|\s*([0-9.]+)\s*ms\s*\|\s*([0-9]+)\s*\|\s*(?:avg[:=]?\s*)?([0-9.]+)\s*ms"
        r"\s*\|\s*(?:max[:=]?\s*)?([0-9.]+)\s*ms"
    )
    wsum, wcount, max_delay = 0.0, 0, 0.0
    for line in text.splitlines():
        m = row.search(line)
        if not m:
            continue
        switches = int(m.group(2))
        avg_delay = float(m.group(3))
        wsum += avg_delay * switches
        wcount += switches
        max_delay = max(max_delay, float(m.group(4)))
    avg = (wsum / wcount) if wcount else None
    return {
        "avg_delay_ms": round(avg, 6) if avg is not None else None,
        "max_delay_ms": max_delay if wcount else None,
    }
