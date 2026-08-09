#!/usr/bin/env python3
"""
plot_fps.py — plot per-scheduler FPS metrics (avg / min / max / p95)
from a MangoHud-derived results.csv as one grouped bar chart.

Expected CSV schema:
    scheduler,avg_fps,min_fps,max_fps,p95_fps

Usage:
    python3 plot_fps.py                # reads ./results.csv
    python3 plot_fps.py path/to.csv    # explicit path
"""

import csv
import os
import sys

import matplotlib.pyplot as plt
import numpy as np

FIGURES_PATH = "figures"

METRICS = ["avg_fps", "p99_fps", "p1_fps"]
METRIC_LABELS = {
    "avg_fps": "Avg FPS",
#    "min_fps": "Min FPS",
#    "max_fps": "Max FPS",
    "p99_fps": "99th percentile FPS",
    "p1_fps": "1st percentile FPS",
}


def load_results(csv_path):
    schedulers, data = [], {m: [] for m in METRICS}
    with open(csv_path, newline="") as f:
        reader = csv.DictReader(f)
        missing = [m for m in METRICS if m not in (reader.fieldnames or [])]
        if missing:
            # Early-exit guard: a header mismatch would otherwise silently
            # produce a blank/garbage chart.
            print(f"ERROR: {csv_path} is missing columns: {missing}")
            print(f"Found columns: {reader.fieldnames}")
            sys.exit(1)
        for row in reader:
            schedulers.append(row["scheduler"])
            for m in METRICS:
                data[m].append(float(row[m]))
    if not schedulers:
        print(f"ERROR: no data rows in {csv_path}")
        sys.exit(1)
    return schedulers, data


def plot(schedulers, data, out_path):
    x = np.arange(len(schedulers))
    n = len(METRICS)
    width = 0.8 / n

    fig, ax = plt.subplots(figsize=(11, 6))
    for i, m in enumerate(METRICS):
        offset = (i - (n - 1) / 2) * width
        bars = ax.bar(x + offset, data[m], width, label=METRIC_LABELS[m])
        ax.bar_label(bars, fmt="%.0f", fontsize=7, padding=2)

    ax.set_xlabel("Scheduler")
    ax.set_ylabel("FPS")
    ax.set_title("Frame-rate metrics per scheduler (MangoHud)")
    ax.set_xticks(x)
    ax.set_xticklabels(schedulers)
    ax.legend()
    ax.grid(axis="y", linestyle="--", alpha=0.4)

    fig.tight_layout()
    fig.savefig(out_path)
    print(f"Saved {out_path}")


def main():
    csv_path = sys.argv[1] if len(sys.argv) > 1 else "results.csv"
    if not os.path.exists(csv_path):
        print(f"ERROR: {csv_path} not found")
        sys.exit(1)

    schedulers, data = load_results(csv_path)

    os.makedirs(FIGURES_PATH, exist_ok=True)
    out_path = os.path.join(FIGURES_PATH, "fps_metrics.pdf")
    plot(schedulers, data, out_path)


if __name__ == "__main__":
    main()