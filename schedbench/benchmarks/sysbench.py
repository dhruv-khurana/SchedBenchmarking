"""
sysbench benchmark implementation.
"""

import re
import subprocess
from typing import List, Optional

from ..config import PERF_STAT_FIELDS, SysbenchOptions
from ..perf_integration import parse_perf_stats

from .base import Benchmark


class SysbenchBenchmark(Benchmark):
    """sysbench CPU, memory, thread, and file I/O benchmarking."""

    def get_headers(self) -> List[str]:
        return [
            "scheduler",
            "benchmark",
            "trial",
            "total_time",
            "total_events",
            "latency_min",
            "latency_avg",
            "latency_max",
            "latency_p95",
            "latency_sum",
            "events_avg",
            "events_stddev",
            "time_avg",
            "time_stddev",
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
        Run a sysbench workload.

        Args:
            scheduler: scheduler name
            benchmark_name: benchmark type (e.g., 'cpu', 'memory', 'threads', 'mutex')
            trial: trial number

        Returns:
            CSV row list, or None if run failed
        """
        opts = SysbenchOptions()
        print(f"\tTrial {trial}")

        # Build sysbench command
        cmd = f"sudo perf stat sysbench {benchmark_name}"
        cmd += f" --threads={opts.threads}"
        cmd += f" --time={opts.time}"

        if benchmark_name == "cpu":
            cmd += f" --cpu-max-prime={opts.cpu_max_prime}"
        elif benchmark_name == "memory":
            cmd += (
                f" --memory-total-size={opts.memory_total_size} "
                f"--memory-scope={opts.memory_scope} "
                f"--memory-hugetlb={opts.memory_hugetlb} "
                f"--memory-oper={opts.memory_oper} "
                f"--memory-access_mode={opts.memory_access_mode}"
            )
        elif benchmark_name == "threads":
            cmd += (
                f" --thread-yields={opts.thread_yields} "
                f"--thread-locks={opts.thread_locks}"
            )
        elif benchmark_name == "mutex":
            cmd += (
                f" --mutex-num={opts.mutex_num} "
                f"--mutex-locks={opts.mutex_locks} "
                f"--mutex-loops={opts.mutex_loops}"
            )
        elif benchmark_name == "fileio":
            cmd += (
                f" --file-num={opts.file_num} "
                f"--file-block-size={opts.file_block_size} "
                f"--file-total-size={opts.file_total_size} "
                f"--file-test-mode={opts.file_test_mode} "
                f"--file-io-mode={opts.file_io_mode} "
                f"--file-async-backlog={opts.file_async_backlog} "
                f"--file-fsync-freq={opts.file_fsync_freq} "
                f"--file-fsync-all={opts.file_fsync_all} "
                f"--file-fsync-end={opts.file_fsync_end} "
                f"--file-fsync-mode={opts.file_fsync_mode} "
                f"--file-merged={opts.file_merged_requests} "
                f"--file-rw-ratio={opts.file_rw_ratio}"
            )

        cmd += " run"

        result = subprocess.run(cmd, shell=True, capture_output=True, text=True)
        output = result.stdout
        perf_output = result.stderr

        # Save log
        log_content = output
        if perf_output:
            log_content += f"\n\n===== perf stat =====\n{perf_output}"
        self.write_log(scheduler, benchmark_name, trial, log_content)

        # Parse sysbench output
        total_time_match = re.search(r"total time:\s+([0-9.]+)", output)
        total_events_match = re.search(r"total number of events:\s+([0-9.]+)", output)

        if not total_time_match or not total_events_match:
            print("\tCould not parse sysbench results.")
            return None

        total_time = float(total_time_match.group(1))
        total_events = float(total_events_match.group(1))

        latency_min = (
            float(re.search(r"min:\s+([0-9.]+)", output).group(1))
            if re.search(r"min:\s+([0-9.]+)", output)
            else 0.0
        )
        latency_avg = (
            float(re.search(r"avg:\s+([0-9.]+)", output).group(1))
            if re.search(r"avg:\s+([0-9.]+)", output)
            else 0.0
        )
        latency_max = (
            float(re.search(r"max:\s+([0-9.]+)", output).group(1))
            if re.search(r"max:\s+([0-9.]+)", output)
            else 0.0
        )
        latency_p95 = (
            float(re.search(r"95th percentile:\s+([0-9.]+)", output).group(1))
            if re.search(r"95th percentile:\s+([0-9.]+)", output)
            else 0.0
        )
        latency_sum = (
            float(re.search(r"sum:\s+([0-9.]+)", output).group(1))
            if re.search(r"sum:\s+([0-9.]+)", output)
            else 0.0
        )

        events_match = re.search(r"events \(avg/stddev\):\s+([0-9.]+)/([0-9.]+)", output)
        time_match = re.search(r"execution time \(avg/stddev\):\s+([0-9.]+)/([0-9.]+)", output)

        events_avg = float(events_match.group(1)) if events_match else 0.0
        events_stddev = float(events_match.group(2)) if events_match else 0.0
        time_avg = float(time_match.group(1)) if time_match else 0.0
        time_stddev = float(time_match.group(2)) if time_match else 0.0

        # Parse perf stats
        perf_stats = parse_perf_stats(perf_output)

        row = [
            scheduler,
            benchmark_name,
            trial,
            total_time,
            total_events,
            latency_min,
            latency_avg,
            latency_max,
            latency_p95,
            latency_sum,
            events_avg,
            events_stddev,
            time_avg,
            time_stddev,
            *perf_stats,
        ]

        print("\tDone")
        return row
