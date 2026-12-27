"""
Helpers for the tests in src/tests: constants, small functions and stand-ins. Plain Python, no pytest fixtures
(those are in src/tests/conftest.py). Nothing here is used by main.py.
"""
import contextlib
import importlib.util
import os
import shutil
import socket
import subprocess
import sys
from itertools import combinations
from pathlib import Path

import pytest
import yaml

from src.testing.test_framework import AmmeterTestFramework
from src.utils.Utils import start_emulators
from src.utils.config import load_config
from src.utils.logger import get_logger

ROOT = Path(__file__).resolve().parents[2]
LOG_DIR = ROOT / "results" / "logs"

# The lowest and highest current each emulator's formula can give, in amperes
EXPECTED_RANGES = {
    "greenlee": (0.01, 100.0),  # V / R: 1-10 V over 0.1-100 Ohm
    "entes": (5.0, 200.0),  # B * K: 0.01-0.1 T times 500-2000
    "circutor": (0.001, 0.1),  # 10 x (0.1-1 V times a time step of 0.001-0.01 s)
}
AMMETERS = list(EXPECTED_RANGES)
RESULT_FIELDS = {"ammeter_type", "status", "current_a", "timestamp", "error"}
SAMPLES = 5
# The ports of config.yaml: the only ones an ammeter may use in the tests
PORTS = {name: settings["port"]
         for name, settings in load_config(str(ROOT / "config" / "config.yaml"))["ammeters"].items()}

log = get_logger("tests")  # The logger instance the test files write with


# ---------------------------------------------------------------------------------------------------------------------
# Logging a test step

@contextlib.contextmanager
def logged_step(description: str, outcomes: list):
    """Write a test step to the log, with its outcome."""
    log.info(f"STEP  {description}")
    try:
        yield
    except pytest.skip.Exception as reason:
        outcomes.append("skipped")
        log.warning(f"SKIP  {description}: {reason}")
        raise
    except (AssertionError, pytest.fail.Exception) as failure:  # The second: pytest.raises saw no error
        outcomes.append("failed")
        log.error(f"FAIL  {description}: {failure}")
        raise
    except (Exception, SystemExit):
        outcomes.append("error")
        log.exception(f"ERROR {description}")
        raise
    outcomes.append("passed")
    log.info(f"PASS  {description}")


# ---------------------------------------------------------------------------------------------------------------------
# Ports, ammeters and the program under test

def close_server(server: socket.socket):
    """Stop listening. shutdown() wakes a thread that waits in accept() on Linux; close() does on Windows."""
    with contextlib.suppress(OSError):
        server.shutdown(socket.SHUT_RDWR)
    server.close()


def listen_on(port: int) -> socket.socket:
    """A plain listener on a configured port, in place of a device or of another program."""
    assert port in PORTS.values(), f"port {port} is not in config.yaml"
    server = socket.socket()
    if os.name != "nt":  # As the emulators do: allow a port whose last connection has only just closed
        server.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    server.bind(("localhost", port))
    server.listen()
    return server


def quiet(config: dict) -> dict:
    """Set the switches that would make a test depend on how config.yaml happens to be set just now."""
    config["error_simulation"] = {"enabled": False}
    config["testing"] = {"busy_ports": [], "sampling": {"measurements_count": SAMPLES, "sampling_frequency_hz": 20}}
    config["analysis"] = {"statistical_metrics": [], "visualization": {"enabled": True, "plot_types": ["time_series"]}}
    return config


def make_framework(**ports) -> AmmeterTestFramework:
    """The framework with your config.yaml, made predictable by quiet(). ports replaces an ammeter's port."""
    framework = AmmeterTestFramework(str(ROOT / "config" / "config.yaml"))
    quiet(framework.config)
    for name, port in ports.items():
        framework.config["ammeters"][name]["port"] = port
        log.debug(f"Test setup: {name} uses port {port!r}")
    return framework


def known_run(name: str, *currents) -> dict:
    """A sampling run with chosen readings; None stands for a failed one."""
    samples = [{"status": "error" if value is None else "ok", "current_a": value, "offset_s": index * 0.05,
                "error": "failed" if value is None else None} for index, value in enumerate(currents)]
    return {"ammeter_type": name, "measurements_count": len(samples), "total_duration_seconds": len(samples) / 20,
            "sampling_frequency_hz": 20, "samples": samples}


def copy_project(folder: Path):
    """A throwaway copy of the program, to run main.py without touching your results. Same ports as yours."""
    for name in ("Ammeters", "src", "config"):
        shutil.copytree(ROOT / name, folder / name, ignore=shutil.ignore_patterns("__pycache__"))
    shutil.copy2(ROOT / "main.py", folder)
    path = folder / "config" / "config.yaml"
    config = quiet(yaml.safe_load(path.read_text(encoding="utf-8")))
    config["result_management"] = {"directory": "results"}
    path.write_text(yaml.safe_dump(config), encoding="utf-8")


def run_main(folder: Path, *arguments) -> subprocess.CompletedProcess:
    """Run main.py with these arguments in a folder, and return the finished process (exit code and output)."""
    done = subprocess.run([sys.executable, "main.py", *arguments], cwd=folder, capture_output=True, text=True,
                          timeout=60, env={**os.environ, "PYTHONDONTWRITEBYTECODE": "1"})
    log.debug(f"main.py {' '.join(arguments)} ended with exit code {done.returncode}\n{done.stdout}{done.stderr}")
    return done


# ---------------------------------------------------------------------------------------------------------------------
# Used by functional.py

NAMES = ["greenlee", "entes", "circutor"]
SOME_BUSY = [list(busy) for count in (1, 2) for busy in combinations(NAMES, count)]  # 6 cases
MATPLOTLIB = importlib.util.find_spec("matplotlib") is not None


def running_framework(error_simulation: dict | None = None):
    """A framework with its three emulators running, set to simulate errors if asked."""
    framework = make_framework()
    if error_simulation:
        framework.config["error_simulation"] = {"enabled": True, "probability": 1, **error_simulation}
        log.warning(f"On purpose: every reply is affected by {error_simulation}")
    start_emulators(framework)
    return framework


@contextlib.contextmanager
def another_program_on(*ammeters):
    """Hold the configured ports of these ammeters, as another program would. It never answers."""
    log.warning(f"On purpose: another program holds the ports {[PORTS[name] for name in ammeters]}")
    servers = []
    try:
        for name in ammeters:
            servers.append(listen_on(PORTS[name]))
        yield
    finally:
        for server in servers:
            close_server(server)


def assert_only_free_ports_are_tested(framework, busy: list):
    """Start the emulators: only the ammeters with free ports are ready; each busy one is skipped, its port named."""
    ready, skipped = start_emulators(framework)
    log.debug(f"ready: {ready}, skipped: {skipped}")
    assert ready == [name for name in NAMES if name not in busy]
    assert sorted(skipped) == sorted(busy)
    for name in busy:
        assert f"port {PORTS[name]}" in skipped[name]
    assert [framework.run_test(name)["status"] for name in ready] == ["ok"] * len(ready)


# ---------------------------------------------------------------------------------------------------------------------
# Used by invalid.py

IMPOSSIBLE_PORTS = [70000, -1, "abc", 0]
MATPLOTLIB = importlib.util.find_spec("matplotlib") is not None
# What each case puts in place of greenlee's port; None keeps the configured port, with nothing listening on it
MISSING_PORTS = {"nobody-listens": None, "too-big": 70000, "negative": -1, "text": "abc", "zero": 0}


def framework_without_greenlee(case: str = "nobody-listens"):
    """A framework whose greenlee has no working port, so each measurement of it fails. case: a key of MISSING_PORTS."""
    port = MISSING_PORTS[case] if MISSING_PORTS[case] is not None else PORTS["greenlee"]
    log.warning(f"On purpose: greenlee points at port {port!r}, where nothing can answer")
    framework = make_framework(greenlee=port)
    framework.config["testing"]["sampling"]["measurements_count"] = 2  # Windows retries for 2 s each
    return framework


def save_file(framework, run_id: str, text: str):
    """Put a bad result file into a temporary archive."""
    log.warning(f"On purpose: writing a bad result file {run_id}.json: {text}")
    (framework.results_dir / f"{run_id}.json").write_text(text, encoding="utf-8")
