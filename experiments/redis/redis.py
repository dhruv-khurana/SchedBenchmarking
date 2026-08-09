import argparse
import csv
import re
import subprocess
import time
from dataclasses import dataclass
from pathlib import Path


ROOT = Path(__file__).resolve().parent
OUTPUT_TXT = ROOT / "redis_output.txt"
OUTPUT_CSV = ROOT / "redis_results.csv"

HEADER_RE = re.compile(r"^======+\s*(.*?)\s*======+$")
BENCHMARK_RE = re.compile(r"(\d+)\s+requests completed in\s+([0-9.]+)\s+seconds")
CLIENT_RE = re.compile(r"(\d+)\s+parallel clients")
PAYLOAD_RE = re.compile(r"(\d+)\s+bytes payload")
THROUGHPUT_RE = re.compile(r"throughput summary:\s*([0-9.]+)")
KEEP_ALIVE_RE = re.compile(r'keep alive:\s*(\d+)')
APPENDONLY_RE = re.compile(r'host configuration "appendonly":\s*(\w+)')
SAVE_RE = re.compile(r'host configuration "save":\s*(.+)')
MULTI_THREAD_RE = re.compile(r"multi-thread:\s*(\w+)")
NUMERIC_RE = re.compile(r"[-+]?\d*\.?\d+")


@dataclass
class RedisBenchmark:
    test: str
    requests: int = 0
    duration: float = 0.0
    clients: int = 0
    payload: int = 0
    keep_alive: int | None = None
    appendonly: str | None = None
    save: str | None = None
    multithread: str | None = None
    throughput: float = 0.0
    avg: float = 0.0
    min: float = 0.0
    p50: float = 0.0
    p95: float = 0.0
    p99: float = 0.0
    max: float = 0.0


def ensure_server_running() -> None:
    for _ in range(20):
        result = subprocess.run(
            ["redis-cli", "ping"],
            capture_output=True,
            text=True,
            check=False,
        )
        if result.returncode == 0 and result.stdout.strip() == "PONG":
            return
        time.sleep(0.25)

    raise RuntimeError("Redis failed to start")


def run_benchmark(output_path: Path, benchmark_args: list[str]) -> None:
    ensure_server_running()
    command = ["redis-benchmark", *benchmark_args]
    try:
        with output_path.open("w", encoding="utf-8") as f:
            completed = subprocess.run(
                command,
                stdout=f,
                stderr=subprocess.STDOUT,
                check=False,
                text=True,
            )
    except FileNotFoundError as e:
        raise RuntimeError("redis-benchmark not found in PATH") from e

    if completed.returncode != 0:
        raise RuntimeError(f"redis-benchmark exited with status {completed.returncode}")


def parse_benchmarks(lines: list[str]) -> list[RedisBenchmark]:
    benchmarks: list[RedisBenchmark] = []
    current: RedisBenchmark | None = None

    for index, line in enumerate(lines):
        stripped = line.strip()
        if not stripped:
            continue

        header_match = HEADER_RE.match(stripped)
        if header_match:
            if current is not None:
                benchmarks.append(current)
            current = RedisBenchmark(test=header_match.group(1))
            continue

        if current is None:
            continue

        benchmark_match = BENCHMARK_RE.search(stripped)
        if benchmark_match:
            current.requests = int(benchmark_match.group(1))
            current.duration = float(benchmark_match.group(2))
            continue

        clients_match = CLIENT_RE.search(stripped)
        if clients_match:
            current.clients = int(clients_match.group(1))
            continue

        payload_match = PAYLOAD_RE.search(stripped)
        if payload_match:
            current.payload = int(payload_match.group(1))
            continue

        throughput_match = THROUGHPUT_RE.search(stripped)
        if throughput_match:
            current.throughput = float(throughput_match.group(1))
            continue

        keep_alive_match = KEEP_ALIVE_RE.search(stripped)
        if keep_alive_match:
            current.keep_alive = int(keep_alive_match.group(1))
            continue

        appendonly_match = APPENDONLY_RE.search(stripped)
        if appendonly_match:
            current.appendonly = appendonly_match.group(1)
            continue

        save_match = SAVE_RE.search(stripped)
        if save_match:
            current.save = save_match.group(1)
            continue

        multi_thread_match = MULTI_THREAD_RE.search(stripped)
        if multi_thread_match:
            current.multithread = multi_thread_match.group(1)
            continue

        if "latency summary" in stripped:
            for candidate in lines[index + 1 :]:
                candidate_stripped = candidate.strip()
                if not candidate_stripped:
                    continue

                metrics = candidate_stripped.split()
                if len(metrics) >= 6 and NUMERIC_RE.fullmatch(metrics[0]):
                    current.avg = float(metrics[0])
                    current.min = float(metrics[1])
                    current.p50 = float(metrics[2])
                    current.p95 = float(metrics[3])
                    current.p99 = float(metrics[4])
                    current.max = float(metrics[5])
                    break

    if current is not None:
        benchmarks.append(current)

    return benchmarks


def write_csv(benchmarks: list[RedisBenchmark], output_path: Path) -> None:
    fieldnames = [
        "test",
        "requests",
        "duration",
        "clients",
        "payload",
        "keep_alive",
        "appendonly",
        "save",
        "multithread",
        "throughput",
        "avg",
        "min",
        "p50",
        "p95",
        "p99",
        "max",
    ]
    # Append to existing CSV instead of overwriting. Write header only if file is missing or empty.
    write_header = not output_path.exists() or output_path.stat().st_size == 0
    mode = "a" if output_path.exists() else "w"
    with output_path.open(mode, encoding="utf-8", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=fieldnames)
        if write_header:
            writer.writeheader()
        for benchmark in benchmarks:
            row = {field: getattr(benchmark, field, "") for field in fieldnames}
            writer.writerow(row)


def main() -> None:
    parser = argparse.ArgumentParser(description="Run redis-benchmark and parse the results")
    parser.add_argument(
        "--benchmark-arg",
        action="append",
        nargs=2,
        metavar=("OPTION", "VALUE"),
        default=[],
        help="Additional argument pair to pass to redis-benchmark (repeatable, e.g. --benchmark-arg -c 50)",
    )
    parser.add_argument("--output-txt", default=str(OUTPUT_TXT), help="Path to the raw benchmark output file")
    parser.add_argument("--output-csv", default=str(OUTPUT_CSV), help="Path to the CSV output file")
    args = parser.parse_args()

    output_txt = Path(args.output_txt)
    output_csv = Path(args.output_csv)

    benchmark_args: list[str] = []
    for option, value in args.benchmark_arg:
        benchmark_args.extend([option, value])

    run_benchmark(output_txt, benchmark_args)
    with output_txt.open("r", encoding="utf-8") as f:
        lines = f.readlines()

    benchmarks = parse_benchmarks(lines)
    write_csv(benchmarks, output_csv)
    print(f"Wrote {len(benchmarks)} benchmarks to {output_csv}")


if __name__ == "__main__":
    main()
