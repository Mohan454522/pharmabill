"""Local Windows-friendly server lifecycle controller (start, stop, restart, status)."""

from __future__ import annotations

import argparse
import ctypes
import json
import os
import signal
import subprocess
import sys
import time
import urllib.error
import urllib.request
import webbrowser
from dataclasses import dataclass
from pathlib import Path

from app.core.config import get_lan_ip, get_settings
from app.core.ids import utc_now_iso

_STILL_ACTIVE = 259
_PROCESS_QUERY_LIMITED_INFORMATION = 0x1000


@dataclass(frozen=True)
class ServerRecord:
    pid: int
    port: int
    started_at: str


def get_pid_file(data_dir: Path) -> Path:
    return data_dir / "pharmabill.pid"


def get_log_file(data_dir: Path) -> Path:
    return data_dir / "pharmabill.log"


def read_pid_record(pid_file: Path) -> ServerRecord | None:
    if not pid_file.is_file():
        return None
    try:
        data = json.loads(pid_file.read_text(encoding="utf-8"))
        return ServerRecord(
            pid=int(data["pid"]),
            port=int(data["port"]),
            started_at=str(data.get("started_at") or ""),
        )
    except (OSError, ValueError, TypeError, KeyError, json.JSONDecodeError):
        return None


def write_pid_record(pid_file: Path, record: ServerRecord) -> None:
    pid_file.parent.mkdir(parents=True, exist_ok=True)
    payload = {
        "pid": record.pid,
        "port": record.port,
        "started_at": record.started_at,
    }
    pid_file.write_text(json.dumps(payload), encoding="utf-8")


def remove_pid_record(pid_file: Path) -> None:
    try:
        pid_file.unlink()
    except FileNotFoundError:
        pass


def is_pid_alive(pid: int) -> bool:
    """Return True if process with pid is currently active."""
    if pid <= 0:
        return False
    if sys.platform == "win32":
        kernel32 = ctypes.windll.kernel32
        handle = kernel32.OpenProcess(_PROCESS_QUERY_LIMITED_INFORMATION, False, pid)
        if not handle:
            return False
        try:
            exit_code = ctypes.c_ulong(0)
            ok = kernel32.GetExitCodeProcess(handle, ctypes.byref(exit_code))
            if not ok:
                return False
            return exit_code.value == _STILL_ACTIVE
        finally:
            kernel32.CloseHandle(handle)
    try:
        os.kill(pid, 0)
        return True
    except OSError:
        return False


def probe_health(port: int, timeout: float = 1.0) -> dict[str, str] | None:
    """Query local /health endpoint; return JSON dict if PharmaBill responds 200 OK."""
    url = f"http://127.0.0.1:{port}/health"
    try:
        with urllib.request.urlopen(url, timeout=timeout) as resp:
            if resp.status != 200:
                return None
            data = json.loads(resp.read().decode("utf-8"))
            if isinstance(data, dict) and data.get("status") == "ok":
                return {str(k): str(v) for k, v in data.items()}
            return None
    except (urllib.error.URLError, OSError, ValueError, json.JSONDecodeError):
        return None


def _terminate_pid(pid: int) -> None:
    if sys.platform == "win32":
        subprocess.run(
            ["taskkill", "/PID", str(pid), "/T", "/F"],
            capture_output=True,
            text=True,
            check=False,
        )
        return
    try:
        os.kill(pid, signal.SIGTERM)
    except OSError:
        pass


def _terminate_and_wait(pid: int, seconds: float = 6.0) -> None:
    if pid == os.getpid():
        return
    _terminate_pid(pid)
    deadline = time.monotonic() + seconds
    while time.monotonic() < deadline and is_pid_alive(pid):
        time.sleep(0.15)


def _owned_health(record: ServerRecord) -> dict[str, str] | None:
    """/health of the PharmaBill named by the PID file, or None if that PID is not PharmaBill.

    After a power cut the PID file is stale and Windows may have given that number to another
    program, so a PID is only ever killed when PharmaBill itself answers for it. (Servers before
    beta.15 do not report their pid.)
    """
    if not is_pid_alive(record.pid):
        return None
    health = probe_health(record.port)
    if health is None or health.get("pid", str(record.pid)) != str(record.pid):
        return None
    return health


def _print_urls(port: int) -> None:
    lan_ip = get_lan_ip()
    print(f"  This PC      : http://localhost:{port}")
    print(f"  Shop Wi-Fi   : http://{lan_ip}:{port}")


def start_server(
    *,
    port: int | None = None,
    migrate: bool = True,
    open_browser: bool = False,
    wait_seconds: float = 15.0,
) -> int:
    """Start PharmaBill cleanly in background with PID & log tracking."""
    settings = get_settings()
    settings.ensure_directories()
    active_port = port or settings.port
    pid_file = get_pid_file(settings.data_dir)
    log_file = get_log_file(settings.data_dir)

    # Only one PharmaBill may run, and it must be this code. A server still running the same
    # version is reused; an older one (left from before an update, or started in another
    # window) is stopped first, because it would keep serving the old code.
    existing = read_pid_record(pid_file)
    health = _owned_health(existing) if existing else None
    if existing and health is not None:
        if health.get("version") == settings.app_version:
            print(f"PharmaBill is already running (PID {existing.pid}, v{health.get('version', '?')}).")
            _print_urls(existing.port)
            if open_browser:
                webbrowser.open(f"http://localhost:{existing.port}")
            return 0
        print(f"Stopping the old PharmaBill (v{health.get('version', '?')}) to start v{settings.app_version}...")
        _terminate_and_wait(existing.pid)
    remove_pid_record(pid_file)

    untracked = probe_health(active_port)
    if untracked is not None:
        if untracked.get("version") == settings.app_version:
            print(f"PharmaBill v{settings.app_version} is already running on port {active_port} in another window.")
            _print_urls(active_port)
            if open_browser:
                webbrowser.open(f"http://localhost:{active_port}")
            return 0
        other_pid = int(untracked["pid"]) if str(untracked.get("pid", "")).isdigit() else None
        if other_pid is None:
            print(f"An old PharmaBill (v{untracked.get('version', '?')}) is running on port {active_port} in another "
                  "window. Close that window (or press Ctrl+C in it), then press Start again.")
            return 1
        print(f"Stopping the old PharmaBill (v{untracked.get('version', '?')}) to start v{settings.app_version}...")
        _terminate_and_wait(other_pid)
        if probe_health(active_port, timeout=0.5) is not None:
            print(f"Port {active_port} is still busy. Close the other PharmaBill window, then try again.")
            return 1

    if migrate:
        print("Applying database migrations...")
        mig = subprocess.run([sys.executable, "-m", "alembic", "upgrade", "head"], check=False)
        if mig.returncode != 0:
            print("Database migration failed. Server was not started.")
            return mig.returncode

    env = os.environ.copy()
    env["PHARMABILL_PORT"] = str(active_port)

    creationflags = 0
    if sys.platform == "win32":
        creationflags = (
            getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0)
            | getattr(subprocess, "CREATE_NO_WINDOW", 0)
        )

    log_fh = log_file.open("a", encoding="utf-8")
    try:
        proc = subprocess.Popen(
            [
                sys.executable,
                "-m",
                "uvicorn",
                "app.main:app",
                "--host",
                "0.0.0.0",
                "--port",
                str(active_port),
            ],
            stdin=subprocess.DEVNULL,
            stdout=log_fh,
            stderr=subprocess.STDOUT,
            env=env,
            creationflags=creationflags,
            close_fds=(sys.platform != "win32"),
        )
    finally:
        log_fh.close()

    record = ServerRecord(pid=proc.pid, port=active_port, started_at=utc_now_iso())
    write_pid_record(pid_file, record)

    deadline = time.monotonic() + max(2.0, wait_seconds)
    health: dict[str, str] | None = None
    while time.monotonic() < deadline:
        if proc.poll() is not None:
            break
        health = probe_health(active_port, timeout=0.6)
        if health is not None:
            break
        time.sleep(0.25)

    if health is None:
        print(f"PharmaBill did not answer /health on port {active_port}. Check log: {log_file}")
        if log_file.is_file():
            tail = log_file.read_text(encoding="utf-8", errors="replace").splitlines()[-12:]
            if tail:
                print("--- Recent Log ---")
                print("\n".join(tail))
        if proc.poll() is not None:
            remove_pid_record(pid_file)
        return 1

    print(f"PharmaBill started (PID {proc.pid}, v{health.get('version', settings.app_version)}).")
    _print_urls(active_port)
    print(f"  Log File     : {log_file}")
    if open_browser:
        webbrowser.open(f"http://localhost:{active_port}")
    return 0


def stop_server(*, port: int | None = None) -> int:
    """Stop the background PharmaBill server started via `start`."""
    settings = get_settings()
    active_port = port or settings.port
    pid_file = get_pid_file(settings.data_dir)
    record = read_pid_record(pid_file)

    if record is not None and _owned_health(record) is not None:
        _terminate_and_wait(record.pid)
        remove_pid_record(pid_file)
        print(f"PharmaBill stopped (PID {record.pid}, port {record.port}).")
        return 0

    remove_pid_record(pid_file)
    other = probe_health(active_port)
    if other is not None:
        if str(other.get("pid", "")).isdigit():
            _terminate_and_wait(int(other["pid"]))
            if probe_health(active_port, timeout=0.5) is None:
                print(f"PharmaBill stopped (PID {other['pid']}, started in another window).")
                return 0
        print(
            f"PharmaBill is running on port {active_port} in another window. "
            "Close that window (or press Ctrl+C in it) to stop it."
        )
        return 1

    print("PharmaBill is already stopped.")
    return 0


def status_server(*, port: int | None = None) -> int:
    """Print live running status, version, PID, and Wi-Fi URLs."""
    settings = get_settings()
    active_port = port or settings.port
    pid_file = get_pid_file(settings.data_dir)
    log_file = get_log_file(settings.data_dir)
    record = read_pid_record(pid_file)

    if record is not None and is_pid_alive(record.pid):
        health = probe_health(record.port)
        ver = health.get("version", "?") if health else "starting"
        print(f"Status         : RUNNING (PID {record.pid}, port {record.port}, v{ver})")
        _print_urls(record.port)
        print(f"  Started At   : {record.started_at}")
        print(f"  Log File     : {log_file}")
        return 0

    health = probe_health(active_port)
    if health is not None:
        print(f"Status         : RUNNING (foreground window, port {active_port}, v{health.get('version', '?')})")
        _print_urls(active_port)
        return 0

    remove_pid_record(pid_file)
    print(f"Status         : STOPPED (configured port {active_port})")
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="PharmaBill local server controller.")
    parser.add_argument("action", choices=["start", "stop", "restart", "status"])
    parser.add_argument("--port", type=int, default=None, help="Port number (default from settings: 8090)")
    parser.add_argument("--no-migrate", action="store_true", help="Skip alembic upgrade head before start")
    parser.add_argument("--open", action="store_true", help="Open browser once started")
    args = parser.parse_args(argv)

    if args.action == "start":
        return start_server(port=args.port, migrate=not args.no_migrate, open_browser=args.open)
    if args.action == "stop":
        return stop_server(port=args.port)
    if args.action == "restart":
        stop_rc = stop_server(port=args.port)
        if stop_rc != 0:
            return stop_rc
        return start_server(port=args.port, migrate=not args.no_migrate, open_browser=args.open)
    return status_server(port=args.port)


if __name__ == "__main__":
    raise SystemExit(main())
