"""
Scheduler loading, verification, and unloading for sched_ext.
"""

import os
import subprocess
import sys
import time
from typing import Optional

from .config import (
    SCHED_ATTACH_WAIT,
    SCHED_SETTLE_WAIT,
    SCX_OPS_PATH,
    SCX_VERIFY_TIMEOUT,
    VERIFY_SCX_VIA_SYSFS,
)


def scx_active_ops() -> Optional[str]:
    """
    Read the active sched_ext scheduler name from sysfs.
    Returns None if it can't be read.
    """
    try:
        with open(SCX_OPS_PATH) as f:
            name = f.read().strip()
            return name or None
    except OSError:
        return None


def confirm_scx_attached(sched: str) -> Optional[bool]:
    """
    Best-effort confirmation that `sched` became the active scheduler.

    Returns:
        True  - confirmed active via sysfs
        False - sysfs is readable but a different/no scheduler is active
        None  - sysfs unavailable; can't verify (caller should NOT skip)
    """
    if not VERIFY_SCX_VIA_SYSFS:
        return None

    stem = sched.replace("scx_", "")  # scx_bpfland -> "bpfland"
    deadline = time.time() + SCX_VERIFY_TIMEOUT
    saw_sysfs = False

    while time.time() < deadline:
        ops = scx_active_ops()
        if ops is not None:
            saw_sysfs = True
            if stem in ops:
                return True
        time.sleep(0.5)

    return False if saw_sysfs else None


def load_scheduler(sched: str) -> Optional[object]:
    """
    Dynamically load a sched_ext scheduler.
    Returns the Popen process object, or None if load failed.
    """
    if sched == "EEVDF":
        return None  # Kernel default, no load needed

    print(f"Loading {sched}...")
    proc = subprocess.Popen(["sudo", sched])
    time.sleep(SCHED_ATTACH_WAIT)

    # Check if the process is still alive
    if proc.poll() is not None:
        print(
            f"!! {sched} exited immediately (PATH? sudo? EBUSY?) — skipping",
            file=sys.stderr,
        )
        return None

    # Verify the scheduler actually became active
    confirmed = confirm_scx_attached(sched)
    if confirmed is False:
        print(
            f"!! {sched} did not become active (sysfs shows: {scx_active_ops()}) "
            f"— skipping to avoid mislabeled data",
            file=sys.stderr,
        )
        unload_scheduler(sched, proc)
        return None
    elif confirmed is True:
        print(f">> {sched} confirmed active ({scx_active_ops()})")
    # confirmed is None => couldn't verify via sysfs; proceed anyway

    return proc


def unload_scheduler(sched: str, proc: object):
    """Unload a scheduler and wait for full detach."""
    print(f"Unloading {sched}...")
    subprocess.run(["sudo", "pkill", "-f", os.path.basename(sched)])
    if proc:
        proc.wait()
    time.sleep(SCHED_SETTLE_WAIT)
