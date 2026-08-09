"""
Utility functions for file handling, CSV operations, and common helpers.
"""

import csv
import getpass
import os
import pwd
import sys
from typing import Dict, List, Optional


def _ensure_output_path(path: str) -> str:
    """Create parent directories and ensure the target file can be written."""
    path = os.path.abspath(path)
    parent = os.path.dirname(path)
    os.makedirs(parent, exist_ok=True)

    if os.geteuid() == 0:
        sudo_user = os.environ.get("SUDO_USER") or getpass.getuser()
        try:
            pw = pwd.getpwnam(sudo_user)
            if not os.path.exists(path):
                with open(path, "a", encoding="utf-8"):
                    pass
            os.chown(parent, pw.pw_uid, pw.pw_gid)
            if os.path.exists(path):
                os.chown(path, pw.pw_uid, pw.pw_gid)
        except Exception as exc:
            print(
                f"Warning: could not adjust ownership for {path}: {exc}",
                file=sys.stderr,
            )

    return path


def load_env_file(path: str) -> Dict[str, str]:
    """Load environment variables from a file."""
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


def ensure_csv_file(
    filename: str, headers: List[str], overwrite_if_mismatch: bool = True
) -> str:
    """
    Ensure a CSV file exists with the correct headers.
    If the file exists but headers don't match, optionally rewrite with new headers.
    Returns the absolute path to the file.
    """
    filename = _ensure_output_path(filename)
    exists = os.path.exists(filename)

    if not exists:
        with open(filename, "w", newline="") as f:
            csv.writer(f).writerow(headers)
        return filename

    # File exists; check headers
    try:
        with open(filename, "r", newline="") as f:
            rows = list(csv.reader(f))
        if rows and rows[0] != headers:
            if overwrite_if_mismatch:
                with open(filename, "w", newline="") as f:
                    writer = csv.writer(f)
                    writer.writerow(headers)
                    writer.writerows(rows[1:])
    except FileNotFoundError:
        pass

    return filename


def write_csv_row(filename: str, row: List, headers: Optional[List[str]] = None):
    """Append a single row to a CSV file."""
    filename = _ensure_output_path(filename)
    exists = os.path.exists(filename)

    with open(filename, "a", newline="") as f:
        if not exists and headers:
            writer = csv.writer(f)
            writer.writerow(headers)
        writer = csv.writer(f)
        writer.writerow(row)


def append_fallback_write(filename: str, row: List) -> bool:
    """
    Attempt to write a row to a CSV file. If permission denied, fall back to /tmp.
    Returns True if written to the original path, False if written to fallback.
    """
    try:
        filename = _ensure_output_path(filename)
        with open(filename, "a", newline="") as f:
            csv.writer(f).writerow(row)
        return True
    except PermissionError:
        fallback_dir = os.path.join("/tmp", f"schedbench_csv_{getpass.getuser()}")
        os.makedirs(fallback_dir, exist_ok=True)
        fallback_path = os.path.join(fallback_dir, os.path.basename(filename))
        print(
            f"Permission denied writing {filename}; "
            f"appending CSV to {fallback_path} instead",
            file=sys.stderr,
        )
        with open(fallback_path, "a", newline="") as f:
            csv.writer(f).writerow(row)
        return False


def safe_write_file(filename: str, content: str) -> bool:
    """
    Write content to a file. If permission denied, fall back to /tmp.
    Returns True if written to original path, False if written to fallback.
    """
    try:
        filename = _ensure_output_path(filename)
        with open(filename, "w") as f:
            f.write(content)
        return True
    except PermissionError:
        fallback_dir = os.path.join("/tmp", f"schedbench_logs_{getpass.getuser()}")
        os.makedirs(fallback_dir, exist_ok=True)
        fallback_path = os.path.join(fallback_dir, os.path.basename(filename))
        print(
            f"Permission denied writing {filename}; "
            f"writing to {fallback_path} instead",
            file=sys.stderr,
        )
        with open(fallback_path, "w") as f:
            f.write(content)
        return False


def ensure_directories(*dirs: str):
    """Ensure multiple directories exist."""
    for d in dirs:
        os.makedirs(d, exist_ok=True)
