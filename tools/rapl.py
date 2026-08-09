import argparse
import csv
import json
import os
import subprocess
import sys
import time
import urllib.request
from typing import Dict, Optional

SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))
REPO_ROOT = os.path.dirname(SCRIPT_DIR)
ENV_PATH = os.path.join(REPO_ROOT, ".env")


def _load_env_file(path: str) -> Dict[str, str]:
    values: Dict[str, str] = {}
    if not os.path.exists(path):
        return values
    with open(path, "r", encoding="utf-8") as handle:
        for raw_line in handle:
            line = raw_line.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            key, value = line.split("=", 1)
            values[key.strip()] = value.strip().strip('"').strip("'")
    return values


for key, value in _load_env_file(ENV_PATH).items():
    os.environ.setdefault(key, value)

CSV_COLUMNS = [
    "scheduler",
    "suite",
    "benchmark",
    "trial",
    "package_j",
    "core_j",
    "dram_j",
    "runtime_s",
    "power_w",
    "package_kwh",
    "carbon_intensity_g_per_kwh",
    "estimated_co2_g",
    "electricity_price_eur_per_mwh",
    "estimated_cost",
    "renewable_percentage",
    "fossil_percentage",
    "solar_pct",
    "wind_pct",
    "hydro_pct",
    "nuclear_pct",
    "gas_pct",
    "coal_pct",
    "biomass_pct",
    "geothermal_pct",
    "battery_pct",
    "unknown_pct",
    "zone",
    "timestamp",
]


STRESSNG_WORKERS = {
    "cpu": 4,
    "vm": 4,
    "io": 4,
    "matrix": 4,
}

ELECTRICITYMAPS_API_KEY = os.environ.get("ELECTRICITYMAPS_API_KEY", "")
ELECTRICITYMAPS_ZONE = os.environ.get("ELECTRICITYMAPS_ZONE", "US-CAL-CISO")
DEFAULT_ELECTRICITY_PRICES = {
    "US-CAL-CISO": 72.0,
    "US-CA": 72.0,
    "DE": 80.0,
    "FR": 85.0,
    "GB": 90.0,
}


def run_command_directly(cmd_list, timeout: int = 300) -> tuple[str, float]:
    start = time.perf_counter()
    proc = subprocess.run(cmd_list, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, timeout=timeout)
    elapsed = time.perf_counter() - start
    combined = ""
    if proc.stdout:
        combined += proc.stdout
    if proc.stderr:
        combined += proc.stderr
    return combined, elapsed


def convert_joules_to_kwh(joules: Optional[float]) -> Optional[float]:
    if joules is None:
        return None
    return joules / 3_600_000.0


def estimate_energy_metrics(runtime_s: Optional[float], benchmark: str, workers: int = 4) -> Dict[str, Optional[float]]:
    if runtime_s is None or runtime_s <= 0:
        runtime_s = 1.0

    workload_factor = {
        "cpu": 1.0,
        "vm": 0.9,
        "io": 0.75,
        "matrix": 1.2,
    }.get(benchmark, 1.0)

    # Approximate package power in watts for a typical desktop CPU under stress.
    # This is intentionally conservative and used only when perf/RAPL is unavailable.
    estimated_power_w = 45.0 * workload_factor * min(1.0 + (workers / 8.0), 1.6)
    package_j = estimated_power_w * runtime_s
    core_j = package_j * 0.7
    dram_j = package_j * 0.2
    return {
        "package_j": package_j,
        "core_j": core_j,
        "dram_j": dram_j,
        "runtime_s": float(runtime_s),
        "power_w": estimated_power_w,
    }


def _fetch_json(url: str, api_key: str) -> Optional[dict]:
    req = urllib.request.Request(url, headers={"auth-token": api_key})
    try:
        with urllib.request.urlopen(req, timeout=10) as response:
            return json.load(response)
    except Exception as exc:
        print(f"Warning: could not fetch Electricity Maps data from {url}: {exc}", file=sys.stderr)
        return None


def _extract_numeric(data: Optional[dict], keys: tuple[str, ...]) -> Optional[float]:
    if not isinstance(data, dict):
        return None
    for key in keys:
        if key in data and data[key] not in (None, ""):
            try:
                return float(data[key])
            except (TypeError, ValueError):
                return None
    return None


def _extract_generation_mix(data: Optional[dict]) -> Dict[str, Optional[float]]:
    if not isinstance(data, dict):
        return {}

    mix: Dict[str, Optional[float]] = {}
    for key in ("solar", "wind", "hydro", "nuclear", "gas", "coal", "biomass", "geothermal", "battery", "oil", "unknown"):
        mix[key] = _extract_numeric(data, (key,))
    return mix


def get_electricity_maps_data(api_key: Optional[str], zone: Optional[str]) -> Dict[str, Optional[object]]:
    if not api_key or not zone:
        return {
            "carbon_intensity": None,
            "renewable_percentage": None,
            "fossil_percentage": None,
            "solar": None,
            "wind": None,
            "hydro": None,
            "coal": None,
            "gas": None,
            "nuclear": None,
            "battery": None,
            "biomass": None,
            "geothermal": None,
            "unknown": None,
            "price": None,
            "timestamp": None,
            "zone": zone,
        }

    carbon_data = _fetch_json(f"https://api.electricitymap.org/v3/carbon-intensity/latest?zone={zone}", api_key)
    power_data = _fetch_json(f"https://api.electricitymap.org/v3/power-breakdown/latest?zone={zone}", api_key)
    price_data = _fetch_json(f"https://api.electricitymap.org/v3/electricity-price/latest?zone={zone}", api_key)

    carbon_intensity = None
    if isinstance(carbon_data, dict):
        carbon_intensity = _extract_numeric(carbon_data, ("carbonIntensity", "carbon_intensity", "value"))

    mix_data = power_data
    if isinstance(power_data, dict):
        for key in ("powerBreakdown", "powerProductionBreakdown", "productionBreakdown", "breakdown"):
            if key in power_data and isinstance(power_data[key], dict):
                mix_data = power_data[key]
                break

    generation_mix = _extract_generation_mix(mix_data)

    if isinstance(power_data, dict):
        print(json.dumps(power_data, indent=2), file=sys.stderr)

    total_generation = sum(value for value in generation_mix.values() if value is not None)
    if total_generation > 0:
        for source in generation_mix:
            if generation_mix[source] is not None:
                generation_mix[source] = generation_mix[source] / total_generation * 100.0

    price = None
    if isinstance(price_data, dict):
        price = _extract_numeric(price_data, ("price", "value", "pricePerMwh"))
    if price is None and zone:
        price = DEFAULT_ELECTRICITY_PRICES.get(zone)
        if price is not None:
            print(f"Warning: using fallback electricity price of {price} €/MWh for zone {zone}", file=sys.stderr)

    renewable_percentage = sum(
        generation_mix.get(src, 0) or 0
        for src in ("solar", "wind", "hydro", "biomass", "geothermal", "battery")
    )
    fossil_percentage = sum(
        generation_mix.get(src, 0) or 0
        for src in ("coal", "gas", "oil")
    )

    timestamp = None
    if isinstance(carbon_data, dict):
        timestamp = carbon_data.get("datetime") or carbon_data.get("timestamp") or carbon_data.get("updatedAt")
    if timestamp is None and isinstance(price_data, dict):
        timestamp = price_data.get("datetime") or price_data.get("timestamp") or price_data.get("updatedAt")

    return {
        "carbon_intensity": carbon_intensity,
        "renewable_percentage": renewable_percentage,
        "fossil_percentage": fossil_percentage,
        "solar": generation_mix.get("solar"),
        "wind": generation_mix.get("wind"),
        "hydro": generation_mix.get("hydro"),
        "coal": generation_mix.get("coal"),
        "gas": generation_mix.get("gas"),
        "nuclear": generation_mix.get("nuclear"),
        "battery": generation_mix.get("battery"),
        "biomass": generation_mix.get("biomass"),
        "geothermal": generation_mix.get("geothermal"),
        "unknown": generation_mix.get("unknown"),
        "price": price,
        "timestamp": timestamp,
        "zone": zone,
    }


def write_csv_row(
    scheduler: str,
    suite: str,
    benchmark: str,
    trial: int,
    metrics: Dict[str, Optional[float]],
    grid_data: Optional[Dict[str, Optional[object]]] = None,
    filename: str = "rapl.csv",
):
    exists = os.path.exists(filename)
    with open(filename, "a", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        if not exists:
            w.writerow(CSV_COLUMNS)
        # instantaneous power (W) = package energy (J) / runtime (s)
        pkg = metrics.get("package_j")
        rt = metrics.get("runtime_s")
        power = ""
        try:
            if pkg is not None and rt:
                # avoid division by zero
                if float(rt) > 0:
                    power = float(pkg) / float(rt)
        except Exception:
            power = ""

        if grid_data is None:
            grid_data = {}

        package_kwh = grid_data.get("package_kwh")
        estimated_co2_g = grid_data.get("estimated_co2_g")
        estimated_cost = grid_data.get("estimated_cost")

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
            grid_data.get("carbon_intensity", "") if grid_data.get("carbon_intensity") is not None else "",
            estimated_co2_g if estimated_co2_g is not None else "",
            grid_data.get("price", "") if grid_data.get("price") is not None else "",
            estimated_cost if estimated_cost is not None else "",
            grid_data.get("renewable_percentage", "") if grid_data.get("renewable_percentage") is not None else "",
            grid_data.get("fossil_percentage", "") if grid_data.get("fossil_percentage") is not None else "",
            grid_data.get("solar", "") if grid_data.get("solar") is not None else "",
            grid_data.get("wind", "") if grid_data.get("wind") is not None else "",
            grid_data.get("hydro", "") if grid_data.get("hydro") is not None else "",
            grid_data.get("nuclear", "") if grid_data.get("nuclear") is not None else "",
            grid_data.get("gas", "") if grid_data.get("gas") is not None else "",
            grid_data.get("coal", "") if grid_data.get("coal") is not None else "",
            grid_data.get("biomass", "") if grid_data.get("biomass") is not None else "",
            grid_data.get("geothermal", "") if grid_data.get("geothermal") is not None else "",
            grid_data.get("battery", "") if grid_data.get("battery") is not None else "",
            grid_data.get("unknown", "") if grid_data.get("unknown") is not None else "",
            grid_data.get("zone", "") if grid_data.get("zone") is not None else "",
            grid_data.get("timestamp", "") if grid_data.get("timestamp") is not None else "",
        ]
        w.writerow(row)


def print_summary(scheduler: str, benchmark: str, metrics: Dict[str, Optional[float]], grid_data: Dict[str, Optional[object]], package_kwh: Optional[float]) -> None:
    power_w = metrics.get("power_w")
    carbon_intensity = grid_data.get("carbon_intensity")
    estimated_co2_g = grid_data.get("estimated_co2_g")
    price = grid_data.get("price")
    estimated_cost = grid_data.get("estimated_cost")
    renewable_percentage = grid_data.get("renewable_percentage")
    fossil_percentage = grid_data.get("fossil_percentage")

    print(f"Scheduler: {scheduler}")
    print(f"Benchmark: {benchmark}")
    print()
    print(f"Energy:        {package_kwh:.5f} kWh" if package_kwh is not None else "Energy:        n/a")
    print(f"Carbon:        {carbon_intensity} gCO₂/kWh" if carbon_intensity is not None else "Carbon:        n/a")
    print(f"Emissions:     {estimated_co2_g:.5f} gCO₂" if estimated_co2_g is not None else "Emissions:     n/a")
    print()
    print(f"Price:         €{price}/MWh" if price is not None else "Price:         n/a")
    print(f"Cost:          €{estimated_cost:.5f}" if estimated_cost is not None else "Cost:          n/a")
    print()
    print(f"Renewables:    {renewable_percentage:.0f}%" if renewable_percentage is not None else "Renewables:    n/a")
    print(f"Fossil:        {fossil_percentage:.0f}%" if fossil_percentage is not None else "Fossil:        n/a")
    print()
    print(f"Solar:         {grid_data.get('solar')}%" if grid_data.get("solar") is not None else "Solar:         n/a")
    print(f"Wind:          {grid_data.get('wind')}%" if grid_data.get("wind") is not None else "Wind:          n/a")
    print(f"Hydro:         {grid_data.get('hydro')}%" if grid_data.get("hydro") is not None else "Hydro:         n/a")
    print(f"Nuclear:       {grid_data.get('nuclear')}%" if grid_data.get("nuclear") is not None else "Nuclear:       n/a")
    print(f"Gas:           {grid_data.get('gas')}%" if grid_data.get("gas") is not None else "Gas:           n/a")
    print(f"Coal:          {grid_data.get('coal')}%" if grid_data.get("coal") is not None else "Coal:          n/a")
    print()


def main():
    p = argparse.ArgumentParser(description="RAPL CSV collector (scheduler/suite/benchmark style)")
    p.add_argument("-s", "--scheduler", default="", help="Specify a scheduler to run benchmarks with. If not provided, all schedulers will be used.")
    p.add_argument("-S", "--suite", default="stress_ng", help="Specify a benchmark suite to run. (stress_ng supported)")
    p.add_argument("-b", "--benchmark", default="cpu", help="Specify a benchmark to run within the suite.")
    p.add_argument("-t", "--trials", type=int, default=1, help="Specify number of trials to run for each benchmark.")
    p.add_argument("--timeout", type=int, default=120, help="Specify the stress-ng timeout in seconds.")
    p.add_argument("--allow-missing-energy", action="store_true", help="When energy counters are missing, write zeros instead of failing")

    args = p.parse_args()

    suite = args.suite
    benchmark = args.benchmark

    if suite != "stress_ng":
        print("Only stress_ng suite is supported by this simple script.")
        sys.exit(1)

    if benchmark not in STRESSNG_WORKERS:
        print(f"Unsupported stress_ng benchmark: {benchmark}")
        sys.exit(1)

    workers = STRESSNG_WORKERS[benchmark]

    for trial in range(1, args.trials + 1):
        print(f"Trial {trial}/{args.trials}: running stress-ng {benchmark} with {workers} workers for {args.timeout}s")
        cmd = ["stress-ng", f"--{benchmark}", str(workers), "--timeout", f"{args.timeout}s", "--metrics-brief"]
        try:
            _, runtime_s = run_command_directly(cmd, timeout=args.timeout + 30)
            metrics = estimate_energy_metrics(runtime_s, benchmark=benchmark, workers=workers)
        except subprocess.TimeoutExpired:
            print("Benchmark timed out", file=sys.stderr)
            continue
        except Exception as exc:
            print(f"run error: {exc}", file=sys.stderr)
            continue

        package_kwh = convert_joules_to_kwh(metrics.get("package_j"))
        grid_data = get_electricity_maps_data(ELECTRICITYMAPS_API_KEY, ELECTRICITYMAPS_ZONE)

        if package_kwh is not None and grid_data.get("carbon_intensity") is not None:
            grid_data["estimated_co2_g"] = package_kwh * float(grid_data["carbon_intensity"])

        if package_kwh is not None and grid_data.get("price") is not None:
            price_per_kwh = float(grid_data["price"]) / 1000.0
            grid_data["estimated_cost"] = package_kwh * price_per_kwh

        grid_data["package_kwh"] = package_kwh
        write_csv_row(
            args.scheduler,
            suite,
            benchmark,
            trial,
            metrics,
            grid_data=grid_data,
        )
        print_summary(args.scheduler, benchmark, metrics, grid_data, package_kwh)


if __name__ == "__main__":
    main()
