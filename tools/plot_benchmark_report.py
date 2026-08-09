#!/usr/bin/env python3
import csv
import os
import statistics
from collections import defaultdict
from typing import Dict, List, Tuple

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt

SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))
REPO_ROOT = os.path.dirname(SCRIPT_DIR)
STRESS_CSV = os.path.join(REPO_ROOT, "results", "csv", "stress_ng_final.csv")
RAPL_CSV = os.path.join(REPO_ROOT, "results", "csv", "rapl.csv")
OUTPUT_DIR = os.path.join(REPO_ROOT, "results", "figures", "benchmark_report")
REPORT_DIR = os.path.join(REPO_ROOT, "results", "reports")
BENCHMARKS = ["cpu", "vm", "io", "matrix"]


def ensure_dirs() -> None:
    os.makedirs(OUTPUT_DIR, exist_ok=True)
    os.makedirs(REPORT_DIR, exist_ok=True)


def load_stress_metrics(path: str) -> Dict[Tuple[str, str], Dict[str, float]]:
    grouped: Dict[Tuple[str, str], List[Dict[str, float]]] = defaultdict(list)
    with open(path, "r", encoding="utf-8", newline="") as handle:
        reader = csv.DictReader(handle)
        for row in reader:
            scheduler = (row.get("scheduler") or "").strip()
            benchmark = (row.get("benchmark") or "").strip()
            if not scheduler or not benchmark:
                continue
            if benchmark not in BENCHMARKS:
                continue
            try:
                grouped[(scheduler, benchmark)].append(
                    {
                        "real_time": float(row.get("real_time", 0) or 0),
                        "bogo_ops": float(row.get("bogo_ops", 0) or 0),
                        "bogo_ops_per_sec_real": float(row.get("bogo_ops_per_sec_real", 0) or 0),
                        "context_switches": float(row.get("context_switches", 0) or 0),
                    }
                )
            except (TypeError, ValueError):
                continue

    aggregated: Dict[Tuple[str, str], Dict[str, float]] = {}
    for key, values in grouped.items():
        if not values:
            continue
        aggregated[key] = {
            "runtime_s": statistics.mean(v["real_time"] for v in values),
            "bogo_ops": statistics.mean(v["bogo_ops"] for v in values),
            "bogo_ops_per_sec": statistics.mean(v["bogo_ops_per_sec_real"] for v in values),
            "context_switches": statistics.mean(v["context_switches"] for v in values),
            "latency_proxy_ms": statistics.mean(
                (v["real_time"] * 1000.0) / v["bogo_ops"] if v["bogo_ops"] else 0.0
                for v in values
            ),
        }
    return aggregated


def load_rapl_metrics(path: str) -> Dict[Tuple[str, str], Dict[str, float]]:
    grouped: Dict[Tuple[str, str], List[Dict[str, float]]] = defaultdict(list)
    with open(path, "r", encoding="utf-8", newline="") as handle:
        reader = csv.DictReader(handle)
        for row in reader:
            scheduler = (row.get("scheduler") or "").strip()
            benchmark = (row.get("benchmark") or "").strip()
            if not scheduler or not benchmark:
                continue
            if benchmark not in BENCHMARKS:
                continue
            try:
                grouped[(scheduler, benchmark)].append(
                    {
                        "package_j": float(row.get("package_j", 0) or 0),
                        "estimated_co2_g": float(row.get("estimated_co2_g", 0) or 0),
                        "runtime_s": float(row.get("runtime_s", 0) or 0),
                    }
                )
            except (TypeError, ValueError):
                continue

    aggregated: Dict[Tuple[str, str], Dict[str, float]] = {}
    for key, values in grouped.items():
        if not values:
            continue
        aggregated[key] = {
            "energy_j": statistics.mean(v["package_j"] for v in values),
            "carbon_g": statistics.mean(v["estimated_co2_g"] for v in values),
            "rapl_runtime_s": statistics.mean(v["runtime_s"] for v in values),
        }
    return aggregated


def merge_metrics(stress_metrics: Dict[Tuple[str, str], Dict[str, float]], rapl_metrics: Dict[Tuple[str, str], Dict[str, float]]) -> List[Dict[str, float]]:
    rows: List[Dict[str, float]] = []
    schedulers = sorted({scheduler for scheduler, _ in stress_metrics.keys()})
    for scheduler in schedulers:
        for benchmark in BENCHMARKS:
            stress = stress_metrics.get((scheduler, benchmark), {})
            rapl = rapl_metrics.get((scheduler, benchmark), {})
            if not stress:
                continue
            rows.append(
                {
                    "scheduler": scheduler,
                    "benchmark": benchmark,
                    "runtime_s": stress.get("runtime_s", 0.0),
                    "bogo_ops_per_sec": stress.get("bogo_ops_per_sec", 0.0),
                    "context_switches": stress.get("context_switches", 0.0),
                    "energy_j": rapl.get("energy_j", 0.0),
                    "carbon_g": rapl.get("carbon_g", 0.0),
                    "latency_proxy_ms": stress.get("latency_proxy_ms", 0.0),
                }
            )
    return rows


def save_markdown_table(rows: List[Dict[str, object]], path: str, title: str) -> None:
    headers = [
        "scheduler",
        "benchmark",
        "bogo_ops_per_sec",
        "context_switches",
        "energy_j",
        "carbon_g",
        "latency_proxy_ms",
    ]
    lines = [f"# {title}", "", "| " + " | ".join(headers) + " |", "| " + " | ".join(["---"] * len(headers)) + " |"]
    for row in rows:
        values = []
        for key in headers:
            value = row.get(key, "")
            if isinstance(value, float):
                if key in {"bogo_ops_per_sec", "context_switches", "energy_j", "carbon_g", "latency_proxy_ms"}:
                    values.append(f"{value:.3f}")
                else:
                    values.append(f"{value}")
            else:
                values.append(str(value))
        lines.append("| " + " | ".join(values) + " |")
    with open(path, "w", encoding="utf-8") as handle:
        handle.write("\n".join(lines) + "\n")


def save_summary_table(summary_rows: List[Dict[str, object]], path: str) -> None:
    headers = [
        "scheduler",
        "avg_bogo_ops_per_sec",
        "avg_context_switches",
        "avg_energy_j",
        "avg_carbon_g",
        "avg_latency_proxy_ms",
        "overall_rank",
    ]
    lines = ["# Table 2 – Summary of Scheduler Performance", "", "| " + " | ".join(headers) + " |", "| " + " | ".join(["---"] * len(headers)) + " |"]
    for row in summary_rows:
        values = []
        for key in headers:
            value = row.get(key, "")
            if isinstance(value, float):
                values.append(f"{value:.3f}")
            else:
                values.append(str(value))
        lines.append("| " + " | ".join(values) + " |")
    with open(path, "w", encoding="utf-8") as handle:
        handle.write("\n".join(lines) + "\n")


def add_value_labels(ax, bars) -> None:
    for bar in bars:
        h = bar.get_height()
        if h != 0:
            ax.text(bar.get_x() + bar.get_width() / 2, h, f"{h:.2f}", ha="center", va="bottom", fontsize=7)


def plot_workload_metrics(rows: List[Dict[str, object]], benchmark: str) -> None:
    schedulers = sorted({row["scheduler"] for row in rows if row["benchmark"] == benchmark})
    values_context = {scheduler: 0.0 for scheduler in schedulers}
    values_bogo = {scheduler: 0.0 for scheduler in schedulers}
    for row in rows:
        if row["benchmark"] != benchmark:
            continue
        values_context[row["scheduler"]] = float(row["context_switches"])
        values_bogo[row["scheduler"]] = float(row["bogo_ops_per_sec"])

    fig, axes = plt.subplots(1, 2, figsize=(14, 5), constrained_layout=True)
    colors = plt.cm.tab10.colors

    x = range(len(schedulers))
    bars1 = axes[0].bar(x, [values_context[s] for s in schedulers], color=[colors[i % len(colors)] for i in range(len(schedulers))])
    axes[0].set_title(f"{benchmark.upper()} - Context switches")
    axes[0].set_ylabel("Context switches")
    axes[0].set_xticks(list(x))
    axes[0].set_xticklabels(schedulers, rotation=20, ha="right")
    axes[0].grid(axis="y", linestyle="--", alpha=0.35)
    add_value_labels(axes[0], bars1)

    bars2 = axes[1].bar(x, [values_bogo[s] for s in schedulers], color=[colors[i % len(colors)] for i in range(len(schedulers))])
    axes[1].set_title(f"{benchmark.upper()} - Bogo Ops/s")
    axes[1].set_ylabel("Bogo Ops/s")
    axes[1].set_xticks(list(x))
    axes[1].set_xticklabels(schedulers, rotation=20, ha="right")
    axes[1].grid(axis="y", linestyle="--", alpha=0.35)
    add_value_labels(axes[1], bars2)

    fig.suptitle(f"{benchmark.upper()} benchmark metrics by scheduler")
    fig.savefig(os.path.join(OUTPUT_DIR, f"figure_{benchmark}_context_bogo.png"), dpi=150)
    plt.close(fig)


def plot_grouped_bars(rows: List[Dict[str, object]], metric: str, title: str, ylabel: str, filename: str) -> None:
    schedulers = sorted({row["scheduler"] for row in rows})
    benchmarks = BENCHMARKS
    values_by_scheduler = {scheduler: [0.0] * len(benchmarks) for scheduler in schedulers}
    for row in rows:
        idx = benchmarks.index(row["benchmark"])
        values_by_scheduler[row["scheduler"]][idx] = float(row[metric])

    fig, ax = plt.subplots(figsize=(12, 6))
    n_sched = len(schedulers)
    width = 0.8 / max(1, n_sched)
    x_positions = list(range(len(benchmarks)))
    colors = plt.cm.tab10.colors

    for idx, scheduler in enumerate(schedulers):
        offsets = [pos + (idx - (n_sched - 1) / 2) * width for pos in x_positions]
        bars = ax.bar(offsets, values_by_scheduler[scheduler], width=width, label=scheduler, color=colors[idx % len(colors)])
        add_value_labels(ax, bars)

    ax.set_title(title)
    ax.set_ylabel(ylabel)
    ax.set_xticks(x_positions)
    ax.set_xticklabels(benchmarks, rotation=0)
    ax.legend(loc="upper left", bbox_to_anchor=(1.01, 1.0))
    ax.grid(axis="y", linestyle="--", alpha=0.35)
    ax.set_axisbelow(True)
    fig.tight_layout()
    fig.savefig(os.path.join(OUTPUT_DIR, filename), dpi=150)
    plt.close(fig)


def plot_heatmap(rows: List[Dict[str, object]], metric: str, title: str, filename: str) -> None:
    schedulers = sorted({row["scheduler"] for row in rows})
    values = []
    for scheduler in schedulers:
        row_vals = []
        for benchmark in BENCHMARKS:
            match = next((r for r in rows if r["scheduler"] == scheduler and r["benchmark"] == benchmark), None)
            if match is None:
                row_vals.append(0.0)
            else:
                row_vals.append(float(match[metric]))
        values.append(row_vals)

    fig, ax = plt.subplots(figsize=(10, 6))
    im = ax.imshow(values, cmap="viridis")
    ax.set_xticks(range(len(BENCHMARKS)))
    ax.set_xticklabels(BENCHMARKS)
    ax.set_yticks(range(len(schedulers)))
    ax.set_yticklabels(schedulers)
    ax.set_title(title)
    ax.set_xlabel("Benchmark")
    ax.set_ylabel("Scheduler")
    for i in range(len(schedulers)):
        for j in range(len(BENCHMARKS)):
            ax.text(j, i, f"{values[i][j]:.0f}", ha="center", va="center", fontsize=8, color="white")
    fig.colorbar(im, ax=ax, shrink=0.9)
    fig.tight_layout()
    fig.savefig(os.path.join(OUTPUT_DIR, filename), dpi=150)
    plt.close(fig)


def build_summary(rows: List[Dict[str, object]]) -> List[Dict[str, object]]:
    summary = []
    for scheduler in sorted({row["scheduler"] for row in rows}):
        subset = [row for row in rows if row["scheduler"] == scheduler]
        avg_bogo = statistics.mean(float(row["bogo_ops_per_sec"]) for row in subset)
        avg_context = statistics.mean(float(row["context_switches"]) for row in subset)
        avg_energy = statistics.mean(float(row["energy_j"]) for row in subset)
        avg_carbon = statistics.mean(float(row["carbon_g"]) for row in subset)
        avg_latency = statistics.mean(float(row["latency_proxy_ms"]) for row in subset)
        summary.append(
            {
                "scheduler": scheduler,
                "avg_bogo_ops_per_sec": avg_bogo,
                "avg_context_switches": avg_context,
                "avg_energy_j": avg_energy,
                "avg_carbon_g": avg_carbon,
                "avg_latency_proxy_ms": avg_latency,
            }
        )

    def rank_key(metric: str, descending: bool = False):
        ordered = sorted(summary, key=lambda x: float(x[metric]), reverse=descending)
        ranks = {}
        for idx, entry in enumerate(ordered, start=1):
            ranks[entry["scheduler"]] = idx
        return ranks

    throughput_rank = rank_key("avg_bogo_ops_per_sec", descending=True)
    context_rank = rank_key("avg_context_switches")
    energy_rank = rank_key("avg_energy_j")
    carbon_rank = rank_key("avg_carbon_g")
    latency_rank = rank_key("avg_latency_proxy_ms")

    for entry in summary:
        scheduler = entry["scheduler"]
        entry["overall_rank"] = statistics.mean(
            [
                throughput_rank[scheduler],
                context_rank[scheduler],
                energy_rank[scheduler],
                carbon_rank[scheduler],
                latency_rank[scheduler],
            ]
        )

    summary.sort(key=lambda x: float(x["overall_rank"]))
    for idx, entry in enumerate(summary, start=1):
        entry["overall_rank"] = idx
    return summary


def main() -> None:
    ensure_dirs()
    stress_metrics = load_stress_metrics(STRESS_CSV)
    rapl_metrics = load_rapl_metrics(RAPL_CSV)
    rows = merge_metrics(stress_metrics, rapl_metrics)

    if not rows:
        raise RuntimeError("No benchmark rows were generated from the input CSVs")

    for benchmark in BENCHMARKS:
        plot_workload_metrics(rows, benchmark)

    plot_grouped_bars(rows, "energy_j", "Figure 3 – Energy consumption", "Energy (J)", "figure_3_energy_consumption.png")
    plot_grouped_bars(rows, "carbon_g", "Figure 4 – Carbon emissions", "Carbon emissions (g)", "figure_4_carbon_emissions.png")
    plot_grouped_bars(rows, "latency_proxy_ms", "Figure 5 – Latency comparison", "Latency proxy (ms/op)", "figure_5_latency_comparison.png")
    plot_heatmap(rows, "context_switches", "Figure 6 – Perfetto trace comparison", "figure_6_perfetto_trace_comparison.png")

    save_markdown_table(rows, os.path.join(REPORT_DIR, "Table_1_complete_benchmark_metrics.md"), "Table 1 – Complete benchmark metrics")
    summary_rows = build_summary(rows)
    save_summary_table(summary_rows, os.path.join(REPORT_DIR, "Table_2_scheduler_summary.md"))

    summary_md = os.path.join(REPORT_DIR, "benchmark_summary.md")
    with open(summary_md, "w", encoding="utf-8") as handle:
        handle.write("# Pico cluster benchmark report\n\n")
        handle.write("Generated figures are in the figures/benchmark_report directory.\n\n")
        handle.write("## Figures\n")
        for name in [
            "figure_cpu_context_bogo.png",
            "figure_vm_context_bogo.png",
            "figure_io_context_bogo.png",
            "figure_matrix_context_bogo.png",
            "figure_3_energy_consumption.png",
            "figure_4_carbon_emissions.png",
            "figure_5_latency_comparison.png",
            "figure_6_perfetto_trace_comparison.png",
        ]:
            handle.write(f"- {name}\n")
        handle.write("\n## Tables\n")
        handle.write("- Table_1_complete_benchmark_metrics.md\n")
        handle.write("- Table_2_scheduler_summary.md\n")

    print(f"Saved figures to {OUTPUT_DIR}")
    print(f"Saved tables to {REPORT_DIR}")


if __name__ == "__main__":
    main()
