"""
RAPL energy metrics collection and carbon/cost estimation.
"""

import csv
import subprocess
import time
from typing import Dict, List, Optional

from ..config import RAPL_CSV_COLUMNS, STRESSNG_WORKERS
from ..utils import ensure_csv_file

from .energy import (
    convert_joules_to_kwh,
    estimate_energy_metrics,
    get_electricity_maps_data,
)


def run_command_directly(cmd_list: List, timeout: int = 300) -> tuple[str, float]:
    """Run a command and return (combined_output, elapsed_seconds)."""
    start = time.perf_counter()
    proc = subprocess.run(
        cmd_list,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
        timeout=timeout,
    )
    elapsed = time.perf_counter() - start
    combined = ""
    if proc.stdout:
        combined += proc.stdout
    if proc.stderr:
        combined += proc.stderr
    return combined, elapsed


def print_summary(
    scheduler: str,
    benchmark: str,
    metrics: Dict[str, Optional[float]],
    grid_data: Dict[str, Optional[object]],
    package_kwh: Optional[float],
):
    """Print a summary of energy and environmental metrics."""
    print(f"Scheduler: {scheduler}")
    print(f"Benchmark: {benchmark}")
    print()
    print(
        f"Energy:        {package_kwh:.5f} kWh"
        if package_kwh is not None
        else "Energy:        n/a"
    )
    carbon_intensity = grid_data.get("carbon_intensity")
    print(
        f"Carbon:        {carbon_intensity} gCO₂/kWh"
        if carbon_intensity is not None
        else "Carbon:        n/a"
    )
    estimated_co2 = grid_data.get("estimated_co2_g")
    print(
        f"Emissions:     {estimated_co2:.5f} gCO₂"
        if estimated_co2 is not None
        else "Emissions:     n/a"
    )
    print()
    price = grid_data.get("price")
    print(
        f"Price:         €{price}/MWh" if price is not None else "Price:         n/a"
    )
    estimated_cost = grid_data.get("estimated_cost")
    print(
        f"Cost:          €{estimated_cost:.5f}"
        if estimated_cost is not None
        else "Cost:          n/a"
    )
    print()
    renewable_pct = grid_data.get("renewable_percentage")
    print(
        f"Renewables:    {renewable_pct:.0f}%"
        if renewable_pct is not None
        else "Renewables:    n/a"
    )
    fossil_pct = grid_data.get("fossil_percentage")
    print(
        f"Fossil:        {fossil_pct:.0f}%"
        if fossil_pct is not None
        else "Fossil:        n/a"
    )
    print()


def append_rapl_metrics(
    scheduler: str,
    suite: str,
    benchmark: str,
    trial: int,
    runtime_s: float,
    workers: Optional[int] = None,
    api_key: Optional[str] = None,
    zone: Optional[str] = None,
    filename: str = "rapl.csv",
    mode: str = "full",
) -> Dict[str, Optional[object]]:
    """
    Estimate energy metrics, fetch grid data, and append a RAPL CSV row.

    Args:
        mode: "full" for complete energy/carbon/cost metrics, "power" for power draw only

    Returns:
        dict of all computed metrics
    """
    if workers is None:
        workers = STRESSNG_WORKERS.get(benchmark, 4)

    metrics = estimate_energy_metrics(runtime_s, benchmark=benchmark, workers=workers)
    package_kwh = convert_joules_to_kwh(metrics.get("package_j"))

    # For power-only mode, skip grid data and energy calculations
    if mode == "power":
        row = [
            scheduler,
            suite,
            benchmark,
            trial,
            metrics.get("package_j", ""),
            metrics.get("core_j", ""),
            metrics.get("dram_j", ""),
            metrics.get("runtime_s", ""),
            metrics.get("power_w", ""),
        ] + [""] * 19  # Empty cells for unused columns

        ensure_csv_file(filename, RAPL_CSV_COLUMNS)
        with open(filename, "a", newline="", encoding="utf-8") as f:
            csv.writer(f).writerow(row)

        print(f"Power metrics saved: {metrics.get('power_w', 'N/A')} W, {metrics.get('package_j', 'N/A')} J")

        return {
            "package_j": metrics.get("package_j"),
            "core_j": metrics.get("core_j"),
            "dram_j": metrics.get("dram_j"),
            "runtime_s": metrics.get("runtime_s"),
            "power_w": metrics.get("power_w"),
        }

    # Full mode: fetch grid data and compute carbon/cost
    grid_data = get_electricity_maps_data(api_key, zone)

    if package_kwh is not None and grid_data.get("carbon_intensity") is not None:
        grid_data["estimated_co2_g"] = (
            package_kwh * float(grid_data["carbon_intensity"])
        )

    if package_kwh is not None and grid_data.get("price") is not None:
        price_per_kwh = float(grid_data["price"]) / 1000.0
        grid_data["estimated_cost"] = package_kwh * price_per_kwh

    grid_data["package_kwh"] = package_kwh

    # Ensure CSV exists with headers
    ensure_csv_file(filename, RAPL_CSV_COLUMNS)

    # Build row
    pkg = metrics.get("package_j")
    rt = metrics.get("runtime_s")
    power = ""
    try:
        if pkg is not None and rt:
            if float(rt) > 0:
                power = float(pkg) / float(rt)
    except Exception:
        power = ""

    row = [
        scheduler,
        suite,
        benchmark,
        trial,
        metrics.get("package_j", ""),
        metrics.get("core_j", ""),
        metrics.get("dram_j", ""),
        metrics.get("runtime_s", ""),
        power,
        package_kwh if package_kwh is not None else "",
        (
            grid_data.get("carbon_intensity", "")
            if grid_data.get("carbon_intensity") is not None
            else ""
        ),
        (
            grid_data.get("estimated_co2_g", "")
            if grid_data.get("estimated_co2_g") is not None
            else ""
        ),
        (
            grid_data.get("price", "")
            if grid_data.get("price") is not None
            else ""
        ),
        (
            grid_data.get("estimated_cost", "")
            if grid_data.get("estimated_cost") is not None
            else ""
        ),
        (
            grid_data.get("renewable_percentage", "")
            if grid_data.get("renewable_percentage") is not None
            else ""
        ),
        (
            grid_data.get("fossil_percentage", "")
            if grid_data.get("fossil_percentage") is not None
            else ""
        ),
        grid_data.get("solar", "") if grid_data.get("solar") is not None else "",
        grid_data.get("wind", "") if grid_data.get("wind") is not None else "",
        grid_data.get("hydro", "") if grid_data.get("hydro") is not None else "",
        grid_data.get("nuclear", "") if grid_data.get("nuclear") is not None else "",
        grid_data.get("gas", "") if grid_data.get("gas") is not None else "",
        grid_data.get("coal", "") if grid_data.get("coal") is not None else "",
        grid_data.get("biomass", "") if grid_data.get("biomass") is not None else "",
        (
            grid_data.get("geothermal", "")
            if grid_data.get("geothermal") is not None
            else ""
        ),
        grid_data.get("battery", "") if grid_data.get("battery") is not None else "",
        grid_data.get("unknown", "") if grid_data.get("unknown") is not None else "",
        grid_data.get("zone", "") if grid_data.get("zone") is not None else "",
        grid_data.get("timestamp", "") if grid_data.get("timestamp") is not None else "",
    ]

    with open(filename, "a", newline="", encoding="utf-8") as f:
        csv.writer(f).writerow(row)

    print_summary(scheduler, benchmark, metrics, grid_data, package_kwh)

    return {
        "package_j": metrics.get("package_j"),
        "core_j": metrics.get("core_j"),
        "dram_j": metrics.get("dram_j"),
        "runtime_s": metrics.get("runtime_s"),
        "power_w": metrics.get("power_w"),
        "package_kwh": package_kwh,
        "carbon_intensity_g_per_kwh": grid_data.get("carbon_intensity"),
        "estimated_co2_g": grid_data.get("estimated_co2_g"),
        "electricity_price_eur_per_mwh": grid_data.get("price"),
        "estimated_cost": grid_data.get("estimated_cost"),
        "renewable_percentage": grid_data.get("renewable_percentage"),
        "fossil_percentage": grid_data.get("fossil_percentage"),
        "solar_pct": grid_data.get("solar"),
        "wind_pct": grid_data.get("wind"),
        "hydro_pct": grid_data.get("hydro"),
        "nuclear_pct": grid_data.get("nuclear"),
        "gas_pct": grid_data.get("gas"),
        "coal_pct": grid_data.get("coal"),
        "biomass_pct": grid_data.get("biomass"),
        "geothermal_pct": grid_data.get("geothermal"),
        "battery_pct": grid_data.get("battery"),
        "unknown_pct": grid_data.get("unknown"),
        "zone": grid_data.get("zone"),
        "timestamp": grid_data.get("timestamp"),
    }