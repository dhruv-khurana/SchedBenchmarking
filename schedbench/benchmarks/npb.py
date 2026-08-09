"""
NAS Parallel Benchmarks (NPB-MPI) implementation.
"""

import os
import re
import subprocess
from typing import List, Optional

from ..config import (
    NPB_BIN_DIR,
    NPB_CLASS,
    NPB_MPIRUN,
    NPB_NPROCS,
    PERF_STAT_FIELDS,
)
from ..perf_integration import perf_available, run_with_perf_sched, run_with_perf_stat

from .base import Benchmark


class NPBBenchmark(Benchmark):
    """NAS Parallel Benchmarks via MPI."""

    def get_headers(self) -> List[str]:
        return [
            "scheduler",
            "benchmark",
            "trial",
            "time_seconds",
            "mops_total",
            "mops_process",
            *PERF_STAT_FIELDS,
        ]

    def run(
        self,
        scheduler: str,
        benchmark_name: str,
        trial: int,
        binary_name: str = "",
        perf_mode: str = "off",
        **kwargs,
    ) -> Optional[List]:
        """
        Run an NPB benchmark. Supports perf integration for throughput and latency.

        Args:
            scheduler: scheduler name
            benchmark_name: kernel name (e.g., 'bt', 'sp', 'cg')
            trial: trial number
            binary_name: optional exact binary path (e.g., 'bt.A.4')
            perf_mode: 'off', 'stat', 'sched', or 'all'

        Returns:
            CSV row list, or None if run failed
        """
        if binary_name:
            binary = (
                binary_name
                if os.path.dirname(binary_name)
                else f"{NPB_BIN_DIR}/{binary_name}"
            )
            label = os.path.basename(binary_name)
            last = label.split(".")[-1]
            nprocs = int(last) if last.isdigit() else NPB_NPROCS
        else:
            binary = f"{NPB_BIN_DIR}/{benchmark_name}.{NPB_CLASS}.{NPB_NPROCS}"
            label = benchmark_name
            nprocs = NPB_NPROCS

        if not os.path.exists(binary):
            print(f"\tBinary not found: {binary}")
            print(f"\tBuild it: make {benchmark_name} CLASS={NPB_CLASS} NPROCS={nprocs}")
            return None

        if perf_mode != "off" and not perf_available():
            print("\tperf not found — running without perf")
            perf_mode = "off"

        base_cmd = [NPB_MPIRUN, "-np", str(nprocs), binary]

        print(f"\tTrial {trial}")

        # Run with appropriate perf integration
        perf_stats = (None,) * 10
        perf_sched = {}
        output = ""
        perf_text = ""

        if perf_mode == "stat":
            output, perf_text, perf_stats = run_with_perf_stat(base_cmd)
        elif perf_mode == "sched":
            output, perf_text, perf_sched = run_with_perf_sched(base_cmd, label, trial)
        elif perf_mode == "all":
            # Pass 1: cheap stat
            output, perf_text_stat, perf_stats = run_with_perf_stat(base_cmd)
            # Pass 2: expensive sched (latency only, discard throughput)
            _out, perf_text_sched, perf_sched = run_with_perf_sched(
                base_cmd, label, trial
            )
            perf_text = (
                perf_text_stat
                + "\n\n===== perf sched (separate pass — latency only) =====\n"
                + perf_text_sched
            )
        else:
            result = subprocess.run(base_cmd, capture_output=True, text=True)
            output = result.stdout + result.stderr

        # Write log
        log_content = output
        if perf_text:
            log_content += f"\n\n===== perf ({perf_mode}) =====\n{perf_text}"
        self.write_log(scheduler, label, trial, log_content)

        # Parse NPB output
        time_match = re.search(r"Time in seconds\s*=\s*([0-9.]+)", output)
        mops_match = re.search(r"Mop/s total\s*=\s*([0-9.]+)", output)
        mopsp_match = re.search(r"Mop/s/process\s*=\s*([0-9.]+)", output)
        verify_match = re.search(r"Verification\s*=\s*(\w+)", output)

        verification = verify_match.group(1) if verify_match else None
        if verification is not None and verification.upper() != "SUCCESSFUL":
            raise RuntimeError(
                f"NPB verification failed for {scheduler} / {label} trial {trial}: "
                f"Verification = {verification}"
            )

        if time_match is None or mops_match is None:
            print(f"\tCould not parse NPB results, skipping row.")
            return None

        time_seconds = float(time_match.group(1))
        mops_total = float(mops_match.group(1))
        mops_process = float(mopsp_match.group(1)) if mopsp_match else None

        row = [
            scheduler,
            label,
            trial,
            time_seconds,
            mops_total,
            mops_process,
            *perf_stats,
        ]

        extra = ""
        if perf_mode in ("stat", "all"):
            extra += (
                f", ctxsw={perf_stats[1]}, mig={perf_stats[2]}, "
                f"cycles={perf_stats[4]}, instr={perf_stats[5]}"
            )
        if perf_mode in ("sched", "all"):
            extra += (
                f", avg_delay={perf_sched.get('avg_delay_ms')}ms, "
                f"max_delay={perf_sched.get('max_delay_ms')}ms"
            )
        print(
            f"\tDone — {time_seconds}s, {mops_total} Mop/s, {mops_process} Mop/s/proc{extra}"
        )

        return row
