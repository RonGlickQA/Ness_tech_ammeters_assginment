"""
pytest fixtures for every test file in this folder; pytest finds them by itself, no import is needed.
Logging: every test writes results/logs/{name}.log (the latest run of that test), with its steps and whatever the
framework and the emulators logged while it ran. Levels: INFO a step starts or passes, DEBUG the values it saw,
WARNING a condition set up on purpose or a skip, ERROR a failed check, ERROR with a traceback (log.exception) an
unexpected error, CRITICAL the configured-port tests cannot start.
"""
import logging
import re
import socket
import sys
import threading
from pathlib import Path
from types import SimpleNamespace

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))  # So that "src" is found however pytest is started

from Ammeters import base_ammeter  # noqa: E402
from src.testing.test_framework import RUN_ID  # noqa: E402
from src.utils.Utils import start_emulators  # noqa: E402
from src.utils.logger import LOGGER_NAME  # noqa: E402
from src.utils.test_helpers import (LOG_DIR, PORTS, close_server, listen_on, log, logged_step,  # noqa: E402
                                    make_framework)


# ---------------------------------------------------------------------------------------------------------------------
# Logging: one file for each test, with its steps

@pytest.fixture(autouse=True)
def test_log(request):
    """Write results/logs/{name}.log while a test runs. Yields the outcome of each of its steps."""
    name = re.sub(r"[^\w.\[\]=-]+", "_", request.node.name)  # A parametrized name may hold odd characters
    LOG_DIR.mkdir(parents=True, exist_ok=True)
    handler = logging.FileHandler(LOG_DIR / f"{name}.log", mode="w", encoding="utf-8")
    handler.setFormatter(logging.Formatter("%(asctime)s %(levelname)-7s %(name)s: %(message)s"))
    project_logger = logging.getLogger(LOGGER_NAME)  # Parent of every logger in the project
    level = project_logger.level
    project_logger.setLevel(logging.DEBUG)
    project_logger.addHandler(handler)
    log.info(f"START {request.node.path.name}::{request.node.name} (run {RUN_ID})")
    failures_before = request.session.testsfailed  # pytest counts a failure before this fixture is torn down

    outcomes = []
    yield outcomes

    if request.session.testsfailed > failures_before:  # Also a failure outside a step, such as in the setup
        verdict, severity = "FAILED", logging.ERROR
    elif "skipped" in outcomes:
        verdict, severity = "SKIPPED", logging.WARNING
    else:
        verdict, severity = "PASSED", logging.INFO
    log.log(severity, f"END   {name}: {verdict}, {outcomes.count('passed')} of {len(outcomes)} steps passed")
    project_logger.removeHandler(handler)
    project_logger.setLevel(level)
    handler.close()


@pytest.fixture
def step(test_log):
    """In a test: with step("what it does"): ..."""
    return lambda description: logged_step(description, test_log)


# ---------------------------------------------------------------------------------------------------------------------
# Emulators and archive

@pytest.fixture(autouse=True)
def stop_emulators(monkeypatch, test_log):
    """
    Emulators serve forever and every test needs the same ports, so they are stopped when a test ends.
    A test that starts them again calls stop_emulators() first. A test whose emulator used another port fails.
    """
    servers, threads, used = [], [], set()
    stopping = threading.Event()

    class ServerSocket(socket.socket):
        """A socket that remembers every emulator's listening socket, so that the test can close it."""

        def listen(self, *args):
            """Listen as usual, and remember this socket and its port."""
            super().listen(*args)
            servers.append(self)
            used.add(self.getsockname()[1])

    real_start = base_ammeter.AmmeterEmulatorBase.start_server

    def start_server(emulator):
        """Run the emulator's server, remembering its thread; an error caused by stop() is not a failure."""
        threads.append(threading.current_thread())
        try:
            real_start(emulator)
        except OSError:
            if not stopping.is_set():  # Not caused by stop(): a real failure
                raise

    def stop():
        """Close every emulator socket and wait for its thread, so that the ports are free again."""
        stopping.set()
        while servers:
            close_server(servers.pop())
        while threads:
            threads.pop().join(timeout=5)
        stopping.clear()

    monkeypatch.setattr(base_ammeter, "socket", SimpleNamespace(**{**vars(socket), "socket": ServerSocket}))
    monkeypatch.setattr(base_ammeter.AmmeterEmulatorBase, "start_server", start_server)
    yield stop
    stop()
    assert used <= set(PORTS.values()), f"emulators used ports that are not in config.yaml: {used}"


@pytest.fixture
def archive(tmp_path):
    """A framework that saves to a temporary folder, not to your results."""
    framework = make_framework()
    framework.results_dir = tmp_path
    return framework


@pytest.fixture
def emulators(stop_emulators):
    """The framework with its three emulators running on the ports of config.yaml."""
    framework = make_framework()
    try:
        _, skipped = start_emulators(framework)
    except SystemExit as stop:  # Every port is busy
        skipped = str(stop.code)
    if skipped:
        log.critical(f"Setup failed, this test cannot run: {skipped}")
        pytest.fail(f"a port is busy, stop main.py or the program using it: {skipped}")
    return framework


@pytest.fixture
def stand_in():
    """
    stand_in(b"1.5") puts a device that always answers 1.5 on greenlee's configured port and returns that port;
    stand_in(None) never answers. Another call for the same port replaces the device.
    """
    devices = {}  # port: (socket, thread or None)

    def serve(server, reply):
        """Answer every request on the stand-in device's socket with the same reply, until it is closed."""
        while True:
            try:
                connection, _ = server.accept()
            except OSError:  # Closed: the device was removed
                return
            with connection:
                connection.recv(1024)
                connection.sendall(reply)

    def remove(port):
        """Remove the stand-in device on this port, if there is one."""
        if port in devices:
            server, thread = devices.pop(port)
            close_server(server)
            if thread:
                thread.join(timeout=5)

    def start(reply: bytes | None, port: int = PORTS["greenlee"]) -> int:
        """Put a stand-in device on a port: it answers reply to every request, or never answers if reply is None."""
        remove(port)
        server, thread = listen_on(port), None
        if reply is not None:
            thread = threading.Thread(target=serve, args=(server, reply), daemon=True)
            thread.start()
        devices[port] = server, thread
        log.warning(f"On purpose: a stand-in device on port {port} answers {reply!r}")
        return port

    yield start
    for port in list(devices):
        remove(port)
