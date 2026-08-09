"""
wrk HTTP load testing benchmark implementation.
"""

import re
import subprocess
from typing import List, Optional

from ..config import PERF_STAT_FIELDS, WrkOptions
from ..perf_integration import parse_perf_stats

from .base import Benchmark


class WrkBenchmark(Benchmark):
    """wrk HTTP load testing."""

    def get_headers(self) -> List[str]:
        return [
            "scheduler",
            "benchmark",
            "trial",
            "duration",
            "threads",
            "connections",
            "latency_ms",
            "requests_per_sec",
            "transfer_per_sec",
            "total_requests",
            *PERF_STAT_FIELDS,
        ]

    def run(
        self,
        scheduler: str,
        benchmark_name: str,
        trial: int,
        **kwargs,
    ) -> Optional[List]:
        """
        Run wrk HTTP load test.

        Args:
            scheduler: scheduler name
            benchmark_name: benchmark name (typically 'nginx')
            trial: trial number

        Returns:
            CSV row list, or None if run failed
        """
        opts = WrkOptions()
        print(f"\tTrial {trial}")

        # Start nginx
        subprocess.run(
            "sudo systemctl start nginx",
            shell=True,
            capture_output=True,
            text=True,
        )

        # Run wrk with perf stat
        cmd = f"sudo perf stat wrk"
        cmd += f" -t{opts.threads}"
        cmd += f" -c{opts.connections}"
        cmd += f" -d{opts.duration}"
        cmd += f" {opts.url}"

        result = subprocess.run(cmd, shell=True, capture_output=True, text=True)
        output = result.stdout + result.stderr
        perf_output = result.stderr

        # Stop nginx
        subprocess.run(
            "sudo systemctl stop nginx",
            shell=True,
            capture_output=True,
            text=True,
        )

        # Save log
        self.write_log(scheduler, benchmark_name, trial, output)

        # Parse wrk output
        latency_match = re.search(r"Latency\s+([\d.]+)", output)
        req_sec_match = re.search(r"Requests/sec:\s+([\d.]+)", output)
        transfer_match = re.search(r"Transfer/sec:\s+([\d.]+)", output)
        total_match = re.search(r"([\d,]+)\s+requests in", output)

        if not all([latency_match, req_sec_match, transfer_match, total_match]):
            print("\tCould not parse wrk results.")
            return None

        latency = float(latency_match.group(1))
        req_sec = float(req_sec_match.group(1))
        transfer = float(transfer_match.group(1))
        total_requests = int(total_match.group(1).replace(",", ""))

        # Parse perf stats
        perf_stats = parse_perf_stats(perf_output)

        row = [
            scheduler,
            benchmark_name,
            trial,
            opts.duration,
            opts.threads,
            opts.connections,
            latency,
            req_sec,
            transfer,
            total_requests,
            *perf_stats,
        ]

        print("\tDone")
        return row
