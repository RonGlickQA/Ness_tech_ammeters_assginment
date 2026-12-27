import os
import random
import socket
import threading
import time
from abc import ABC, abstractmethod

from src.utils.logger import get_logger

ERROR_TYPES = ("no_reply", "bad_value", "delay")
log = get_logger("emulator")


class AmmeterEmulatorBase(ABC):
    """Base class of the emulators: a TCP server that answers its one command with a measured current."""
    command: bytes  # The only request this ammeter answers; each subclass sets it

    def __init__(self, port: int, error_simulation: dict | None = None):
        """Store the port, and read and check the error-simulation settings (off unless enabled)."""
        self.port = port
        self.name = type(self).__name__
        self.ready = threading.Event()  # Set once the port is open, or could not be opened
        self.start_error = None  # Why the port could not be opened

        # Error simulation is off unless the settings say enabled: true
        settings = error_simulation or {}
        self.error_probability = settings.get("probability", 0) if settings.get("enabled") else 0
        self.error_types = settings.get("types") or list(ERROR_TYPES)
        self.delay_seconds = settings.get("delay_seconds", 0.2)
        if not 0 <= self.error_probability <= 1:
            raise ValueError(f"error_simulation.probability must be between 0 and 1, got {self.error_probability}")
        unknown = [name for name in self.error_types if name not in ERROR_TYPES]
        if unknown:
            raise ValueError(f"Unknown error types {unknown}. Available: {list(ERROR_TYPES)}")
        if self.delay_seconds < 0:
            raise ValueError(f"error_simulation.delay_seconds cannot be negative, got {self.delay_seconds}")

    def start_server(self):
        """
        Starts the server to listen for client requests.
        The server will run indefinitely, handling one client request at a time.
        """
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as server:
            # Linux/macOS keep a closed connection's port busy for a while; allow an immediate restart.
            if os.name != "nt":  # On Windows this option would let two servers share a port
                server.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            try:
                if self.port == 0:  # bind() would accept it and pick a random port, which no client knows
                    raise OverflowError("port must be 1-65535")
                server.bind(('localhost', self.port))
                server.listen()
            except (OSError, OverflowError, TypeError) as error:  # Port busy, or not a usable port number
                self.start_error = error
                log.error(f"{self.name} could not start on port {self.port}: {error}")
                self.ready.set()
                return  # Whoever started the server reads start_error
            print(f"{self.name} is running on port {self.port}")
            log.info(f"{self.name} is running on port {self.port}")
            self.ready.set()
            while True:
                conn, address = server.accept()
                with conn:
                    print(f"Connected by {address}")
                    request = conn.recv(1024)
                    log.debug(f"{self.name} received {request!r} from {address[0]}:{address[1]}")
                    if request == self.command:
                        self._reply(conn)
                    else:
                        log.warning(f"{self.name} ignored an unknown command: {request!r}")

    def _reply(self, conn: socket.socket):
        """Answer one measurement request, possibly with a simulated error."""
        error = random.choice(self.error_types) if random.random() < self.error_probability else None
        if error:
            print(f"{self.name}: simulating {error}")
            log.warning(f"{self.name} is simulating an error: {error}")
        if error == "no_reply":
            return  # The connection is closed without an answer
        if error == "delay":
            time.sleep(self.delay_seconds)

        current = self.measure_current()
        reply = "ERR" if error == "bad_value" else str(current)
        try:
            conn.sendall(reply.encode('utf-8'))
            log.debug(f"{self.name} replied {reply}")
        except OSError as send_error:  # The client stopped waiting; keep serving
            print(f"{self.name}: reply not sent ({send_error})")
            log.warning(f"{self.name} could not send its reply: {send_error}")

    @abstractmethod
    def measure_current(self) -> float:
        """
        This method must be implemented by each subclass to provide the specific
        logic for current measurement.
        """
