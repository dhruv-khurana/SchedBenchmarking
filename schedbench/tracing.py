"""
Perfetto tracing integration for benchmark profiling.
"""

import http.server
import os
import signal
import socket
import subprocess
import sys
import threading
import time
import traceback
import urllib.parse
import webbrowser
from functools import partial
from typing import Callable, Optional, Tuple

from .config import PERFETTO_CONFIG, TRACEBOX_PATH, TRACE_PATH


def run_perfetto_trace(
    scheduler: str,
    suite: str,
    benchmark: str,
    benchmark_function: Callable,
    serve_host: Optional[str] = None,
    serve_port: int = 9001,
    forward_port: Optional[int] = None,
    open_browser: bool = True,
) -> None:
    """
    Wrap benchmark execution with Perfetto tracing and launch the UI afterwards.
    """
    os.makedirs(TRACE_PATH, exist_ok=True)
    trace_file = os.path.join(TRACE_PATH, f"{scheduler}_{suite}_{benchmark}.pftrace")
    tracebox_path = TRACEBOX_PATH
    config_file = os.path.abspath(PERFETTO_CONFIG)

    print(
        "========================================\n"
        f"Starting tracebox Recording\n"
        f"Scheduler : {scheduler}\n"
        f"Suite : {suite}\n"
        f"Benchmark : {benchmark}\n"
        f"Output : {trace_file}\n"
        "========================================"
    )

    tracebox_cmd = [tracebox_path, "--txt", "-c", config_file, "-o", trace_file]

    sudo_check = subprocess.run(
        ["sudo", "-n", "true"],
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        text=True,
    )

    is_root = os.geteuid() == 0
    if not is_root:
        tracebox_cmd = ["sudo"] + tracebox_cmd
        if sudo_check.returncode == 0:
            print("Using passwordless sudo to launch tracebox")
        else:
            print("Using sudo to launch tracebox; you may be prompted for your password")
    else:
        print("Running tracebox as root")

    use_pipe_stderr = is_root or sudo_check.returncode == 0
    try:
        perfetto_proc = subprocess.Popen(
            tracebox_cmd,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE if use_pipe_stderr else None,
            stdin=sys.stdin if not use_pipe_stderr else subprocess.DEVNULL,
            text=True,
            preexec_fn=os.setsid if not is_root else None,
        )
    except Exception as exc:
        print(f"Failed to start tracebox: {exc}")
        return

    print("tracebox=========================running...")
    time.sleep(2)

    try:
        benchmark_function()
    finally:
        print("Stopping tracebox recording...")
        if not is_root:
            os.killpg(os.getpgid(perfetto_proc.pid), signal.SIGINT)
        else:
            perfetto_proc.send_signal(signal.SIGINT)
        try:
            perfetto_proc.wait(timeout=30)
        except subprocess.TimeoutExpired:
            print("tracebox did not exit in time, killing process...")
            if not is_root:
                os.killpg(os.getpgid(perfetto_proc.pid), signal.SIGKILL)
            else:
                perfetto_proc.kill()
            perfetto_proc.wait(timeout=10)

    stdout, stderr = perfetto_proc.communicate()
    if stdout:
        print(stdout)
    if stderr is not None:
        print(stderr)
    else:
        print("stderr not captured because tracebox was launched with interactive sudo.")
    print("Return code:", perfetto_proc.returncode)

    print("Trace exists:", os.path.exists(trace_file))
    print("Absolute trace path:", os.path.abspath(trace_file))

    if os.path.exists(trace_file) and os.path.getsize(trace_file) > 0:
        size = os.path.getsize(trace_file)
        print(
            "========================================\n"
            f"tracebox Trace Saved\n"
            f"Location : {trace_file}\n"
            f"Size : {size}\n"
            "========================================"
        )

        if not open_browser:
            print("Skipping Perfetto UI launch because --perfetto-no-open-browser was requested.")
            return

        try:
            server, ssh_process = launch_perfetto_ui(
                trace_file,
                serve_host=serve_host,
                serve_port=serve_port,
                forward_port=forward_port,
                open_browser=open_browser,
            )
        except Exception as exc:
            print("launch_perfetto_ui failed:", exc)
            traceback.print_exc()
            return

        print("\nPerfetto UI should now be available in your browser.")
        print("Keep this process running while you inspect the trace, then press Ctrl+C to stop.")
        try:
            while True:
                time.sleep(1)
        except KeyboardInterrupt:
            print("\nShutting down Perfetto trace server...")
        finally:
            server.shutdown()
            server.server_close()
            if ssh_process is not None:
                ssh_process.terminate()
    else:
        print(f"tracebox trace missing after stop: {trace_file}")


def launch_perfetto_ui(
    trace_file: str,
    serve_host: Optional[str] = None,
    serve_port: int = 9001,
    forward_port: Optional[int] = None,
    open_browser: bool = True,
) -> Tuple[http.server.ThreadingHTTPServer, Optional[subprocess.Popen]]:
    """
    Serve a Perfetto trace file and open it in the Perfetto UI.
    Returns (http_server, ssh_process_or_none).
    """
    port = serve_port or 9001
    trace_file = os.path.abspath(trace_file)
    trace_dir = os.path.dirname(trace_file)
    trace_name = os.path.basename(trace_file)

    os.chdir(trace_dir)

    print(f"PORT = {port}")
    print(f"trace_dir = {trace_dir}")
    print(f"trace_file exists = {os.path.exists(trace_file)}")

    ssh_connection = "SSH_CONNECTION" in os.environ
    if serve_host:
        host = serve_host
    elif ssh_connection:
        host = socket.getfqdn()
        try:
            host = socket.gethostbyname(host)
        except Exception:
            host = subprocess.check_output(["hostname", "-I"], text=True).split()[0]
    else:
        host = subprocess.check_output(["hostname", "-I"], text=True).split()[0]

    class LoggingHandler(http.server.SimpleHTTPRequestHandler):
        def log_message(self, format, *args):
            print(self.address_string(), "-", format % args)

        def end_headers(self):
            self.send_header("Access-Control-Allow-Origin", "*")
            self.send_header("Access-Control-Allow-Methods", "GET, OPTIONS")
            self.send_header("Access-Control-Allow-Headers", "Range, Content-Type")
            super().end_headers()

        def do_OPTIONS(self):
            self.send_response(204)
            self.send_header("Access-Control-Allow-Origin", "*")
            self.send_header("Access-Control-Allow-Methods", "GET, OPTIONS")
            self.send_header("Access-Control-Allow-Headers", "Range, Content-Type")
            self.end_headers()

    handler = partial(LoggingHandler, directory=trace_dir)

    print("Creating HTTP server...")
    try:
        server = http.server.ThreadingHTTPServer(("0.0.0.0", port), handler)
    except OSError as exc:
        if exc.errno == 98:
            raise RuntimeError(
                f"Port {port} is already in use. "
                f"Free it or choose a different --perfetto-port."
            )
        raise

    print("HTTP server successfully created")
    print("Listening on", server.server_address)

    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()

    local_url = f"http://127.0.0.1:{port}/{urllib.parse.quote(trace_name)}"
    remote_url = f"http://{host}:{port}/{urllib.parse.quote(trace_name)}"
    ssh_process = None

    if serve_host and forward_port and not ssh_connection:
        ssh_cmd = [
            "ssh",
            "-o",
            "StrictHostKeyChecking=accept-new",
            "-o",
            "ExitOnForwardFailure=yes",
            "-N",
            "-L",
            f"{forward_port}:127.0.0.1:{port}",
            serve_host,
        ]
        print("Starting SSH tunnel:", " ".join(ssh_cmd))
        try:
            ssh_process = subprocess.Popen(
                ssh_cmd,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.PIPE,
                text=True,
            )
            time.sleep(1)
        except Exception as exc:
            print("Failed to start SSH tunnel:", exc)

        accessible_url = f"http://127.0.0.1:{forward_port}/{urllib.parse.quote(trace_name)}"
    elif serve_host or ssh_connection:
        accessible_url = remote_url
    else:
        accessible_url = local_url

    ui_url = f"http://ui.perfetto.dev/#!/?url={urllib.parse.quote(accessible_url, safe=':/?&=')}"

    print("Perfetto trace server URL:", accessible_url)
    print("Open this URL in the Perfetto UI if the browser does not launch automatically.")

    if open_browser:
        print(f"Opening Perfetto UI URL: {ui_url}")
        _open_browser_url(ui_url)

    return server, ssh_process


def _open_browser_url(url: str) -> bool:
    """Attempt to open a URL in the default browser."""
    if not url:
        return False

    sudo_user = os.environ.get("SUDO_USER")
    if sudo_user:
        env = os.environ.copy()
        for key in ("DISPLAY", "WAYLAND_DISPLAY", "XAUTHORITY"):
            if key in os.environ:
                env[key] = os.environ[key]
        try:
            subprocess.run(
                ["sudo", "-u", sudo_user, "xdg-open", url],
                env=env,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                check=False,
            )
            print(f"Attempted to open browser as original user: {sudo_user}")
            return True
        except Exception as exc:
            print("Failed to open browser as original user:", exc)

    try:
        return webbrowser.open(url, new=2)
    except Exception as exc:
        print("webbrowser.open failed:", exc)
        return False
