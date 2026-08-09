"""
stress-ng benchmark implementation.
"""

import re
import subprocess
from typing import List, Optional

from ..config import PERF_BIN, PERF_STAT_FIELDS, STRESSNG_WORKERS
from ..perf_integration import parse_perf_stats, perf_available
from ..utils import append_fallback_write

from .base import Benchmark


class StressNGBenchmark(Benchmark):
    """stress-ng CPU and system stress testing."""

    def get_headers(self) -> List[str]:
        return [
            "scheduler",
            "benchmark",
            "trial",
            "bogo_ops",
            "real_time",
            "usr_time",
            "sys_time",
            "bogo_ops_per_sec_real",
            "bogo_ops_per_sec_cpu",
            *PERF_STAT_FIELDS,
        ]

    def run(
        self,
        scheduler: str,
        benchmark_name: str,
        trial: int,
        workers: Optional[int] = None,
        timeout_seconds: int = 120,
        **kwargs,
    ) -> Optional[List]:
        """
        Run a stress-ng stressor.

        Args:
            scheduler: scheduler name
            benchmark_name: stressor name (e.g., 'cpu', 'vm', 'io', 'matrix')
            trial: trial number
            workers: number of workers (default from STRESSNG_WORKERS)
            timeout_seconds: timeout for the run

        Returns:
            CSV row list, or None if run failed
        """
        if workers is None:
            workers = STRESSNG_WORKERS.get(benchmark_name, 4)

        print(f"\tTrial {trial}/{kwargs.get('trials', 10)}")

        # Build command, optionally wrapped with perf stat
        cmd = [
            "stress-ng",
            f"--{benchmark_name}",
            str(workers),
            "--timeout",
            f"{timeout_seconds}s",
            "--metrics-brief",
        ]

        if perf_available():
            cmd = [PERF_BIN, "stat", "--"] + cmd

        result = subprocess.run(cmd, capture_output=True, text=True)
        output = result.stdout + result.stderr

        # Save raw log
        self.write_log(scheduler, benchmark_name, trial, output)

        if result.returncode != 0:
            print("\tstress-ng failed.")
            return None

        # Parse stress-ng metrics
        metric_match = re.search(
            r"stress-ng:\s+metrc:\s+\[\d+\]\s+"
            r"\w+\s+"
            r"(\d+)\s+"
            r"([\d.]+)\s+"
            r"([\d.]+)\s+"
            r"([\d.]+)\s+"
            r"([\d.]+)\s+"
            r"([\d.]+)",
            output,
        )

        if metric_match is None:
            print("\tCould not parse metrics.")
            return None

        bogo_ops = int(metric_match.group(1))
        real_time = float(metric_match.group(2))
        usr_time = float(metric_match.group(3))
        sys_time = float(metric_match.group(4))
        bogo_ops_per_sec_real = float(metric_match.group(5))
        bogo_ops_per_sec_cpu = float(metric_match.group(6))

        # Parse perf stats
        perf_stats = parse_perf_stats(result.stderr)

        row = [
            scheduler,
            benchmark_name,
            trial,
            bogo_ops,
            real_time,
            usr_time,
            sys_time,
            bogo_ops_per_sec_real,
            bogo_ops_per_sec_cpu,
            *perf_stats,
        ]

        # Try to write; fall back to /tmp if permission denied
        success = append_fallback_write(self.csv_path, row)
        if success:
            print("\tDone")
        else:
            print("\tDone (logged to /tmp)")

        return row
