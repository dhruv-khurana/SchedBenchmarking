"""
schedbench: Scheduler benchmarking harness for sched_ext evaluation.

This script runs a suite of benchmarks (NPB, stress-ng, sysbench, wrk) across
multiple schedulers (EEVDF, sched_ext variants) and collects performance metrics
including throughput, latency, CPU counters, and optional energy/temperature data.
"""

import argparse
import os
import sys
from typing import Optional

from .config import (
    BENCHMARKS,
    CSV_PATH,
    ENV_PATH,
    LOGPATH,
    SCHEDULERS,
    TRACE_PATH,
)
from .benchmarks import (
    NPBBenchmark,
    StressNGBenchmark,
    SysbenchBenchmark,
    WrkBenchmark,
)
from .monitoring import start_temperature_monitor
from .monitoring.rapl import append_rapl_metrics
from .scheduler import load_scheduler, unload_scheduler
from .tracing import run_perfetto_trace
from .utils import ensure_directories, load_env_file


def build_arg_parser() -> argparse.ArgumentParser:
    """Build the CLI argument parser."""
    parser = argparse.ArgumentParser(
        prog="schedbench",
        description="Benchmark sched_ext schedulers against CFS",
    )
    parser.add_argument(
        "-s",
        "--scheduler",
        default="",
        help="Run benchmarks with a specific scheduler (default: all)",
    )
    parser.add_argument(
        "-S", "--suite", default="", help="Run a specific benchmark suite"
    )
    parser.add_argument(
        "-b", "--benchmark", default="", help="Run a specific benchmark"
    )
    parser.add_argument(
        "-t",
        "--trials",
        type=int,
        default=10,
        help="Number of trials per benchmark (default: 10)",
    )
    parser.add_argument(
        "--timeout",
        type=int,
        default=120,
        help="Timeout for stress-ng in seconds (default: 120)",
    )
    parser.add_argument(
        "-B",
        "--npb-binary",
        default="",
        help="Exact NPB binary to run (e.g., bt.A.4)",
    )
    parser.add_argument(
        "-P",
        "--perf-mode",
        choices=["off", "stat", "sched", "all"],
        default="off",
        help="Profile NPB runs with perf (default: off)",
    )
    parser.add_argument(
        "--perfetto",
        action="store_true",
        help="Wrap benchmark execution with Perfetto tracing",
    )
    parser.add_argument(
        "--perfetto-host",
        default=None,
        help="Remote host for serving Perfetto trace",
    )
    parser.add_argument(
        "--perfetto-port",
        type=int,
        default=9001,
        help="HTTP port for Perfetto trace server (default: 9001)",
    )
    parser.add_argument(
        "--perfetto-forward-port",
        type=int,
        default=None,
        help="Local SSH forward port for Perfetto trace",
    )
    parser.add_argument(
        "--perfetto-no-open-browser",
        action="store_true",
        help="Save Perfetto trace without opening browser",
    )
    parser.add_argument(
        "--temperature",
        action="store_true",
        help="Monitor CPU temperature during benchmarks",
    )
    parser.add_argument(
        "--rapl",
        nargs="?",
        const="full",
        choices=["full", "power"],
        default=None,
        help="Collect RAPL metrics: 'full' (energy/carbon/cost) or 'power' (power draw only)",
    )
    return parser


def run_benchmark(
    scheduler: str,
    suite: str,
    benchmark_name: str,
    trials: int,
    npb_binary: str = "",
    perf_mode: str = "off",
    timeout: int = 120,
    rapl_mode: Optional[str] = None,
    use_temperature: bool = False,
    api_key: Optional[str] = None,
    zone: Optional[str] = None,
):
    """
    Run a benchmark and optionally collect temperature/RAPL data.
    """
    # Map suite to benchmark class
    suite_classes = {
        "npb": NPBBenchmark(os.path.join(CSV_PATH, "npb.csv"), os.path.join(LOGPATH, "npb")),
        "stress_ng": StressNGBenchmark(
            os.path.join(CSV_PATH, "stress_ng_final.csv"),
            os.path.join(LOGPATH, "stress_ng"),
        ),
        "sysbench": SysbenchBenchmark(
            os.path.join(CSV_PATH, "sysbench.csv"),
            os.path.join(LOGPATH, "sysbench"),
        ),
        "wrk": WrkBenchmark(
            os.path.join(CSV_PATH, "wrk.csv"),
            os.path.join(LOGPATH, "wrk"),
        ),
    }

    if suite not in suite_classes:
        print(f"Unknown suite: {suite}", file=sys.stderr)
        return

    benchmark_obj = suite_classes[suite]
    benchmark_obj.ensure_csv()

    # Start temperature monitoring if requested
    temp_monitor = None
    if use_temperature:
        result = start_temperature_monitor(
            scheduler,
            suite,
            benchmark_name,
            os.path.join(CSV_PATH, "temperature.csv"),
            trials,
        )
        if result:
            stop_event, thread = result
            temp_monitor = (stop_event, thread)

    try:
        # Run trials
        for trial in range(1, trials + 1):
            kwargs = {
                "trials": trials,
                "timeout_seconds": timeout,
                "perf_mode": perf_mode,
                "binary_name": npb_binary,
            }

            row = benchmark_obj.run(scheduler, benchmark_name, trial, **kwargs)
            if row:
                benchmark_obj.write_row(row)

                # Optionally collect RAPL metrics based on runtime
                if rapl_mode and suite != "wrk":
                    try:
                        runtime_s = row[3] if len(row) > 3 else None
                        if runtime_s:
                            append_rapl_metrics(
                                scheduler,
                                suite,
                                benchmark_name,
                                trial,
                                float(runtime_s),
                                api_key=api_key,
                                zone=zone,
                                filename=os.path.join(CSV_PATH, "rapl.csv"),
                                mode=rapl_mode,
                            )
                    except Exception as e:
                        print(f"Warning: RAPL collection failed: {e}", file=sys.stderr)

    finally:
        if temp_monitor:
            stop_event, thread = temp_monitor
            stop_event.set()
            thread.join()


def main():
    """Main entry point."""
    # Load environment variables from .env if present
    env_vars = load_env_file(ENV_PATH)
    for key, value in env_vars.items():
        if key not in os.environ:
            os.environ[key] = value

    # Parse arguments
    parser = build_arg_parser()
    args = parser.parse_args()

    # Ensure output directories exist
    ensure_directories(LOGPATH, CSV_PATH, TRACE_PATH)

    # Determine which schedulers and suites to run
    sched_list = [args.scheduler] if args.scheduler else SCHEDULERS
    suite_map = (
        {args.suite: BENCHMARKS[args.suite]} if args.suite else BENCHMARKS
    )

    # API key and zone for RAPL/energy
    api_key = os.environ.get("ELECTRICITYMAPS_API_KEY")
    zone = os.environ.get("ELECTRICITYMAPS_ZONE", "US-CAL-CISO")

    # Main loop: iterate over schedulers and suites
    for sched in sched_list:
        sched_proc = None

        # Load the scheduler
        if sched != "EEVDF":
            sched_proc = load_scheduler(sched)
            if sched_proc is None:
                continue

        try:
            for suite, benchmarks in suite_map.items():
                bench_list = (
                    [args.benchmark] if args.benchmark else benchmarks
                )

                for benchmark in bench_list:
                    # Define benchmark function for Perfetto tracing
                    def benchmark_fn(
                        s=sched,
                        su=suite,
                        b=benchmark,
                    ):
                        run_benchmark(
                            s,
                            su,
                            b,
                            args.trials,
                            args.npb_binary,
                            args.perf_mode,
                            args.timeout,
                            args.rapl,
                            args.temperature,
                            api_key,
                            zone,
                        )

                    # Run with or without Perfetto tracing
                    if args.perfetto:
                        run_perfetto_trace(
                            sched,
                            suite,
                            benchmark,
                            benchmark_fn,
                            serve_host=args.perfetto_host,
                            serve_port=args.perfetto_port,
                            forward_port=args.perfetto_forward_port,
                            open_browser=not args.perfetto_no_open_browser,
                        )
                    else:
                        benchmark_fn()

        finally:
            # Always unload scheduler, even if an error occurred
            if sched_proc is not None:
                unload_scheduler(sched, sched_proc)


if __name__ == "__main__":
    main()