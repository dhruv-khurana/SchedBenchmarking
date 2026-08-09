"""
CPU temperature monitoring during benchmark runs.
"""

import csv
import os
import threading
import time
from typing import Optional, Tuple

from ..utils import ensure_csv_file


def collect_temperature(
    stop_event: threading.Event,
    sched: str,
    suite: str,
    benchmark: str,
    filename: str,
    trials: int = 10,
):
    """
    Collect temperature samples in a background thread until stop_event is set.
    Writes min/max/avg to CSV when done.
    """
    print("Temperature thread started")
    temperatures = []

    while not stop_event.is_set():
        try:
            with open("/sys/class/thermal/thermal_zone1/temp") as f:
                temp = int(f.read().strip()) / 1000.0
                print("Current temperature:", temp)
                temperatures.append(temp)
        except Exception as e:
            print("Temperature error:", e)

        time.sleep(1)

    if not temperatures:
        print("No temperature samples collected")
        return

    temp_min = min(temperatures)
    temp_max = max(temperatures)
    temp_avg = sum(temperatures) / len(temperatures)

    print("Temperature results:")
    print(f"  Min: {temp_min}")
    print(f"  Max: {temp_max}")
    print(f"  Avg: {temp_avg}")

    # Ensure CSV exists with headers
    headers = [
        "scheduler",
        "suite",
        "benchmark",
        "trial",
        "temp_min",
        "temp_max",
        "temp_avg",
    ]
    ensure_csv_file(filename, headers)

    # Append row
    with open(filename, "a", newline="") as f:
        writer = csv.writer(f)
        writer.writerow([sched, suite, benchmark, trials, temp_min, temp_max, temp_avg])


def start_temperature_monitor(
    sched: str, suite: str, benchmark: str, filename: str, trials: int = 10
) -> Optional[Tuple[threading.Event, threading.Thread]]:
    """
    Start a background temperature monitoring thread.
    Returns (stop_event, thread) tuple, or None if temperature file not available.
    """
    if not os.path.exists("/sys/class/thermal/thermal_zone1/temp"):
        print("Warning: temperature monitoring file not found")
        return None

    stop_event = threading.Event()
    thread = threading.Thread(
        target=collect_temperature,
        args=(stop_event, sched, suite, benchmark, filename, trials),
        daemon=False,
    )
    thread.start()
    return stop_event, thread
