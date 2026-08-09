"""
Abstract base class for benchmark implementations.
"""

import csv
import os
from abc import ABC, abstractmethod
from typing import List, Optional

from ..utils import ensure_csv_file, safe_write_file


class Benchmark(ABC):
    """
    Abstract base class for benchmark implementations.
    """

    def __init__(self, csv_path: str, log_path: str):
        self.csv_path = csv_path
        self.log_path = log_path
        os.makedirs(self.log_path, exist_ok=True)

    @abstractmethod
    def get_headers(self) -> List[str]:
        """Return CSV column headers for this benchmark."""
        pass

    @abstractmethod
    def run(
        self,
        scheduler: str,
        benchmark_name: str,
        trial: int,
        **kwargs,
    ) -> Optional[List]:
        """
        Run the benchmark and return a row list to append to CSV, or None if failed.
        Subclasses should call safe_write_file() to save logs.
        """
        pass

    def ensure_csv(self):
        """Ensure the CSV file exists with correct headers."""
        headers = self.get_headers()
        ensure_csv_file(self.csv_path, headers, overwrite_if_mismatch=False)

    def write_row(self, row: List):
        """Append a row to the CSV file."""
        with open(self.csv_path, "a", newline="") as f:
            csv.writer(f).writerow(row)

    def write_log(self, scheduler: str, benchmark: str, trial: int, content: str):
        """Write raw benchmark output to a log file."""
        log_file = os.path.join(
            self.log_path, f"{scheduler}_{benchmark}_trial_{trial}.log"
        )
        safe_write_file(log_file, content)
        return log_file
