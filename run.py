"""Start locally with python run.py; cloud hosts can set PORT."""

import os
import socket
import sys

import uvicorn

HOST = "0.0.0.0"
FIRST_PORT = 8000


def port_is_free(port: int) -> bool:
    """Windows lets two apps share a port when one uses 127.0.0.1 and the other 0.0.0.0.

    The browser then reaches the other app, with no error here. So check both addresses.
    """
    for host in ("127.0.0.1", HOST):
        with socket.socket() as probe:
            if os.name != "nt":  # allow a quick restart; on Windows this option would hide the clash
                probe.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            try:
                probe.bind((host, port))
            except OSError:
                return False
    return True


def choose_port() -> int:
    """PORT is used exactly as given. Without it, take the first free port from 8000."""
    if os.getenv("PORT"):
        port = int(os.environ["PORT"])
        if not port_is_free(port):
            sys.exit(f"Port {port} is not available. Another program may be using it. Set PORT to another number.")
        return port
    for port in range(FIRST_PORT, FIRST_PORT + 20):
        if port_is_free(port):
            return port
        print(f"Port {port} is used by another program, trying the next one.", flush=True)
    sys.exit("No free port found. Close another app, or set PORT to a free port.")


if __name__ == "__main__":
    port = choose_port()
    print(f"Open ResumeTick at http://127.0.0.1:{port}", flush=True)
    uvicorn.run("app.main:app", host=HOST, port=port)
