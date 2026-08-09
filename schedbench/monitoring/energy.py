"""
Energy estimation and Electricity Maps API integration.
"""

import json
import sys
import urllib.request
from typing import Dict, Optional

from ..config import DEFAULT_ELECTRICITY_PRICES


def estimate_energy_metrics(
    runtime_s: Optional[float], benchmark: str, workers: int = 4
) -> Dict[str, Optional[float]]:
    """
    Estimate energy consumption based on runtime and benchmark type.
    Uses heuristic power models per workload.
    """
    if runtime_s is None or runtime_s <= 0:
        runtime_s = 1.0

    workload_factor = {
        "cpu": 1.0,
        "vm": 0.9,
        "io": 0.75,
        "matrix": 1.2,
    }.get(benchmark, 1.0)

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


def convert_joules_to_kwh(joules: Optional[float]) -> Optional[float]:
    """Convert joules to kilowatt-hours."""
    if joules is None:
        return None
    return joules / 3_600_000.0


def _fetch_json(url: str, api_key: str) -> Optional[dict]:
    """Fetch JSON from a URL with API key authentication."""
    req = urllib.request.Request(url, headers={"auth-token": api_key})
    try:
        with urllib.request.urlopen(req, timeout=10) as response:
            return json.load(response)
    except Exception as exc:
        print(
            f"Warning: could not fetch from {url}: {exc}",
            file=sys.stderr,
        )
        return None


def _extract_numeric(data: Optional[dict], keys: tuple) -> Optional[float]:
    """Extract a numeric value from nested dict using fallback keys."""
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
    """Extract power generation mix percentages from API response."""
    if not isinstance(data, dict):
        return {}
    mix: Dict[str, Optional[float]] = {}
    for key in (
        "solar",
        "wind",
        "hydro",
        "nuclear",
        "gas",
        "coal",
        "biomass",
        "geothermal",
        "battery",
        "oil",
        "unknown",
    ):
        mix[key] = _extract_numeric(data, (key,))
    return mix


def get_electricity_maps_data(
    api_key: Optional[str], zone: Optional[str]
) -> Dict[str, Optional[object]]:
    """
    Fetch current electricity grid data from Electricity Maps API.
    Falls back to defaults if API is unavailable.
    """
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

    carbon_data = _fetch_json(
        f"https://api.electricitymap.org/v3/carbon-intensity/latest?zone={zone}",
        api_key,
    )
    power_data = _fetch_json(
        f"https://api.electricitymap.org/v3/power-breakdown/latest?zone={zone}",
        api_key,
    )
    price_data = _fetch_json(
        f"https://api.electricitymap.org/v3/electricity-price/latest?zone={zone}",
        api_key,
    )

    carbon_intensity = None
    if isinstance(carbon_data, dict):
        carbon_intensity = _extract_numeric(
            carbon_data, ("carbonIntensity", "carbon_intensity", "value")
        )

    mix_data = power_data
    if isinstance(power_data, dict):
        for key in (
            "powerBreakdown",
            "powerProductionBreakdown",
            "productionBreakdown",
            "breakdown",
        ):
            if key in power_data and isinstance(power_data[key], dict):
                mix_data = power_data[key]
                break

    generation_mix = _extract_generation_mix(mix_data)

    # Normalize to percentages
    total_generation = sum(value for value in generation_mix.values() if value is not None)
    if total_generation > 0:
        for source in generation_mix:
            if generation_mix[source] is not None:
                generation_mix[source] = generation_mix[source] / total_generation * 100.0

    # Get electricity price
    price = None
    if isinstance(price_data, dict):
        price = _extract_numeric(price_data, ("price", "value", "pricePerMwh"))
    if price is None and zone:
        price = DEFAULT_ELECTRICITY_PRICES.get(zone)
        if price is not None:
            print(
                f"Warning: using fallback electricity price of {price} €/MWh for zone {zone}",
                file=sys.stderr,
            )

    # Calculate renewable and fossil percentages
    renewable_percentage = sum(
        generation_mix.get(src, 0) or 0
        for src in ("solar", "wind", "hydro", "biomass", "geothermal", "battery")
    )
    fossil_percentage = sum(
        generation_mix.get(src, 0) or 0 for src in ("coal", "gas", "oil")
    )

    # Get timestamp
    timestamp = None
    if isinstance(carbon_data, dict):
        timestamp = (
            carbon_data.get("datetime")
            or carbon_data.get("timestamp")
            or carbon_data.get("updatedAt")
        )
    if timestamp is None and isinstance(price_data, dict):
        timestamp = (
            price_data.get("datetime")
            or price_data.get("timestamp")
            or price_data.get("updatedAt")
        )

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
