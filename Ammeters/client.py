from socket import socket, AF_INET, SOCK_STREAM


def request_current_from_ammeter(port: int, command: bytes, timeout: float = 5.0) -> float | None:
    """
    Send a command to an ammeter and return the current in amperes, or None if it sent no data.
    Raises OSError on a connection problem or timeout, ValueError on a non-numeric reply.
    """
    with socket(AF_INET, SOCK_STREAM) as s:
        s.settimeout(timeout)  # Never wait forever for a silent device
        s.connect(('localhost', port))
        s.sendall(command)
        data = s.recv(1024)
        if not data:
            print("No data received.")
            return None
        current = float(data.decode('utf-8'))
        print(f"Received current measurement from port {port}: {current} A")
        return current

