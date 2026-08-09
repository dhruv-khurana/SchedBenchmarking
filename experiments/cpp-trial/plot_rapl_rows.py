import csv
from pathlib import Path

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt

row_a = "EEVDF,stress_ng,cpu,1,8100.0,5670.0,1620.0,120.0,67.5,0.00225,181.0,0.40724999999999995,72.0,0.00016199999999999998,64.17310974997488,30.128526960538203,51.95300733005321,3.9537102118686613,5.33688121297319,5.698363289486896,30.128526960538203,0.0,0.9589316196405262,1.9705793754393013,,0.0,US-CAL-CISO,2026-07-15T21:00:00.000Z"
row_b = "EEVDF,stress_ng,cpu,1,8104.698415,5673.288891,1620.939683,120.069606,67.500000,0.002251,166.000000,0.373717,72.000000,0.000162,67.206410,27.366659,50.762975,7.304473,6.335805,5.426931,27.366659,0.000000,0.920832,1.882325,,,US-CAL-CISO,2026-07-16T21:00:00.000Z"

rows = [row_a, row_b]
labels = ["from prompt (2026-07-15)", "from raplC.csv (2026-07-16)"]

parsed = []
for row in rows:
    values = next(csv.reader([row]))
    parsed.append({
        "package_j": float(values[4]),
        "core_j": float(values[5]),
        "dram_j": float(values[6]),
        "runtime_s": float(values[7]),
        "power_w": float(values[8]),
        "package_kwh": float(values[9]),
        "carbon_intensity": float(values[10]),
        "estimated_co2": float(values[11]),
        "price": float(values[12]),
        "estimated_cost": float(values[13]),
        "renewable_pct": float(values[14]),
        "fossil_pct": float(values[15]),
        "solar_pct": float(values[16]),
        "wind_pct": float(values[17]),
        "hydro_pct": float(values[18]),
        "nuclear_pct": float(values[19]),
        "gas_pct": float(values[20]),
        "coal_pct": float(values[21]),
        "biomass_pct": float(values[22]),
        "geothermal_pct": float(values[23]),
    })

metrics = [
    ("Package J", "package_j"),
    ("Core J", "core_j"),
    ("DRAM J", "dram_j"),
    ("Power W", "power_w"),
    ("CO2 g", "estimated_co2"),
    ("Cost", "estimated_cost"),
    ("Renewables %", "renewable_pct"),
]

fig, axes = plt.subplots(len(metrics), 1, figsize=(8, 2.4 * len(metrics)), sharex=True)
for ax, (title, key) in zip(axes, metrics):
    vals = [v[key] for v in parsed]
    ax.bar(labels, vals, color=["#4C78A8", "#F58518"])
    ax.set_title(title)
    ax.set_ylabel(key)
    ax.grid(axis="y", alpha=0.3)

axes[-1].set_xlabel("CSV row")
plt.tight_layout()
output = Path("rapl_row_comparison.png")
plt.savefig(output, dpi=150)
print(f"Saved plot to {output}")
