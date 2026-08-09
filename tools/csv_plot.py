import argparse
import csv
import os
from collections import defaultdict

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
from matplotlib.patches import Patch

SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))
REPO_ROOT = os.path.dirname(SCRIPT_DIR)

GREY = "#999999"
RED = "#d62728"
GREEN = "#2ca02c"

FIGURES_PATH = os.path.join(REPO_ROOT, "results", "figures")
DEFAULT_METRICS = [
    "package_j",
    "core_j",
    "dram_j",
    "runtime_s",
    "power_w",
    "package_kwh",
    "carbon_intensity_g_per_kwh",
    "estimated_co2_g",
    "estimated_cost",
    "renewable_percentage",
    "fossil_percentage",
]


def get_avg_metrics(file, metric, benchmark=None):
    grouped = defaultdict(list)
    schedulers = set()
    benchmarks = set()

    with open(file, "r", newline="", encoding="utf-8") as csvfile:
        reader = csv.DictReader(csvfile)
        fieldnames = reader.fieldnames or []

        for row in reader:
            if benchmark is not None and "benchmark" in fieldnames and row.get("benchmark") != benchmark:
                continue

            scheduler = row.get("scheduler", "")
            bench_name = row.get("benchmark", "")
            if not scheduler or not bench_name:
                continue

            schedulers.add(scheduler)
            benchmarks.add(bench_name)

            try:
                value = float(row[metric])
            except (KeyError, ValueError):
                continue

            grouped[(scheduler, bench_name)].append(value)

    averages = {}
    for key, values in grouped.items():
        averages[key] = sum(values) / len(values)

    return averages, sorted(schedulers), sorted(benchmarks)


def plot_metric_by_scheduler_and_benchmark(file, metric, benchmark=None, output_dir=FIGURES_PATH):
    averages, schedulers, benchmarks = get_avg_metrics(file, metric, benchmark)
    if not schedulers:
        print(f"No data found for metric {metric}")
        return

    fig, ax = plt.subplots(figsize=(max(8, len(benchmarks) * 1.8), 5.5))
    n_schedulers = len(schedulers)
    width = 0.8 / max(1, n_schedulers)
    bar_width = width * 0.85  # leaves a visible gap between bars in the same group
    x_positions = list(range(len(benchmarks)))

    for bench_idx, bench in enumerate(benchmarks):
        bench_values = [averages.get((scheduler, bench), 0.0) for scheduler in schedulers]
        present = [v for v in bench_values if v != 0.0]
        min_val = min(present) if present else None
        max_val = max(present) if present else None

        for sched_idx, scheduler in enumerate(schedulers):
            value = bench_values[sched_idx]

            if value == 0.0 or min_val == max_val:
                color = GREY
            elif value == min_val:
                color = RED
            elif value == max_val:
                color = GREEN
            else:
                color = GREY

            offset = bench_idx + (sched_idx - (n_schedulers - 1) / 2) * width
            bar = ax.bar(offset, value, width=bar_width, color=color)[0]

            if value != 0.0:
                label = f"{value:.3e}" if abs(value) >= 1000 else f"{value:.2f}"
                ax.text(
                    bar.get_x() + bar.get_width() / 2,
                    bar.get_height(),
                    label,
                    ha="center",
                    va="bottom",
                    fontsize=8,
                )
                ax.text(
                    bar.get_x() + bar.get_width() / 2,
                    0,
                    scheduler,
                    ha="center",
                    va="bottom",
                    rotation=90,
                    fontsize=7,
                    color="white",
                )

    ax.set_title(f"Average {metric} by benchmark and scheduler")
    ax.set_ylabel(f"Average {metric}")
    ax.set_xticks([pos for pos in x_positions])
    ax.set_xticklabels(benchmarks, rotation=45, ha="right")
    legend_handles = [
        Patch(facecolor=RED, label="Lowest value"),
        Patch(facecolor=GREEN, label="Highest value"),
        Patch(facecolor=GREY, label="Other"),
    ]
    ax.legend(handles=legend_handles, title="Bar value", loc="upper left", bbox_to_anchor=(1.01, 1.0))
    ax.grid(axis="y", alpha=0.3)
    ax.set_xlabel("Benchmark")
    ax.set_ylim(0, max(1.0, max(averages.values()) * 1.15) if averages else 1.0)

    plt.tight_layout()
    os.makedirs(output_dir, exist_ok=True)
    benchmark_name = benchmark or "all"
    output_path = os.path.join(output_dir, f"{benchmark_name}_{metric}.png")
    plt.savefig(output_path, dpi=150)
    plt.close(fig)
    print(f"Saved {output_path}")


def parse_args(argv=None):
    parser = argparse.ArgumentParser(description="Plot CSV metrics by scheduler and benchmark")
    parser.add_argument("file")
    parser.add_argument("metrics", nargs="*", help="Metrics to plot. Defaults to a standard set")
    parser.add_argument("--benchmark", default=None, help="Optional benchmark filter")
    parser.add_argument("--output-dir", default=FIGURES_PATH, help="Directory for the generated plots")

    return parser.parse_args(argv)


def main(argv=None):
    args = parse_args(argv)
    metrics = args.metrics or DEFAULT_METRICS

    for metric in metrics:
        plot_metric_by_scheduler_and_benchmark(args.file, metric, args.benchmark, args.output_dir)


if __name__ == "__main__":
    main()
