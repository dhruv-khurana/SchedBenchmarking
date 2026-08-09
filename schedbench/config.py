"""
Configuration, constants, and data structures for schedbench.
"""

import os
from dataclasses import dataclass

# ============================================================================
# Paths
# ============================================================================

SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))
REPO_ROOT = os.path.dirname(SCRIPT_DIR)

# All run output lands under results/ at the repo root.
LOGPATH = os.path.join(REPO_ROOT, "results", "logs")
CSV_PATH = os.path.join(REPO_ROOT, "results", "csv", "raw")
TRACE_PATH = os.path.join(REPO_ROOT, "results", "traces")
ENV_PATH = os.path.join(REPO_ROOT, ".env")

# tracebox and its recording config live at the repo root.
TRACEBOX_PATH = os.path.join(REPO_ROOT, "tracebox")
PERFETTO_CONFIG = os.path.join(REPO_ROOT, "config.pbtx")

# ============================================================================
# Benchmarks & Schedulers
# ============================================================================

BENCHMARKS = {
    "sysbench": ["cpu", "threads", "mutex", "memory"],
    "wrk": ["nginx"],
    "stress_ng": ["cpu", "vm", "io", "matrix"],
    "npb": ["bt"],  # add sp, cg, ep, ft, is, lu, mg later if you want
}

SCHEDULERS = [
    "EEVDF",
    "scx_bpfland",
    "scx_rlfifo",
    "scx_flow",
    "scx_lavd",
    "scx_rusty",
    "scx_simple",
]

# ============================================================================
# NPB Configuration
# ============================================================================

NPB_BIN_DIR = os.path.join(REPO_ROOT, "npb-bin")  # compiled NPB-MPI binaries
NPB_CLASS = "A"  # problem size: S, W, A, B, C, D, E
NPB_NPROCS = 4  # MUST match the compiled binary; BT/SP need a perfect square
NPB_MPIRUN = "mpirun"  # or "mpiexec"

# ============================================================================
# Scheduler Load/Verify Timing
# ============================================================================

SCHED_ATTACH_WAIT = 3  # seconds to allow a scheduler to attach
SCHED_SETTLE_WAIT = 2  # seconds to allow full detach before loading the next
SCX_VERIFY_TIMEOUT = 15  # seconds to wait for sysfs to confirm active scheduler
VERIFY_SCX_VIA_SYSFS = True  # use sysfs verification
SCX_OPS_PATH = "/sys/kernel/sched_ext/root/ops"

# ============================================================================
# Perf Configuration
# ============================================================================

PERF_BIN = "perf"

# ============================================================================
# Energy & Electricity Maps
# ============================================================================

DEFAULT_ELECTRICITYMAPS_API_KEY = ""
DEFAULT_ELECTRICITYMAPS_ZONE = "US-CAL-CISO"
DEFAULT_ELECTRICITY_PRICES = {
    "US-CAL-CISO": 72.0,
    "US-CA": 72.0,
    "DE": 80.0,
    "FR": 85.0,
    "GB": 90.0,
}

# ============================================================================
# Dataclasses for Options
# ============================================================================


@dataclass
class SysbenchOptions:
    """Options for sysbench benchmarks."""

    threads: int = 32
    time: int = 90
    cpu_max_prime: int = 300000
    memory_block_size: int = 64
    memory_total_size: int = 1024 * 1024 * 1024 * 1024
    memory_scope: str = "global"
    memory_hugetlb: str = "off"
    memory_oper: str = "read"
    memory_access_mode: str = "seq"
    thread_yields: int = 1000
    thread_locks: int = 8
    mutex_num: int = 2048
    mutex_locks: int = 100000
    mutex_loops: int = 400000
    file_num: int = 512
    file_block_size: int = 16384
    file_total_size: int = 1024 * 1024 * 1024 * 8
    file_test_mode: str = "rndrd"
    file_io_mode: str = "sync"
    file_async_backlog: int = 128
    file_fsync_freq: int = 10
    file_fsync_all: str = "off"
    file_fsync_end: str = "on"
    file_fsync_mode: str = "fsync"
    file_merged_requests: int = 0
    file_rw_ratio: int = 1


@dataclass
class WrkOptions:
    """Options for wrk load testing."""

    threads: int = 32
    connections: int = 100
    duration: str = "90"
    url: str = "http://localhost"


# ============================================================================
# Stress-ng Worker Configuration
# ============================================================================

STRESSNG_WORKERS = {
    "cpu": 4,
    "vm": 4,
    "io": 4,
    "matrix": 4,
}

# ============================================================================
# CSV Column Schemas
# ============================================================================

RAPL_CSV_COLUMNS = [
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

PERF_STAT_FIELDS = (
    "task_clock_msec",
    "context_switches",
    "cpu_migrations",
    "page_faults",
    "cycles",
    "instructions",
    "branches",
    "branch_misses",
    "seconds_user",
    "seconds_sys",
)
