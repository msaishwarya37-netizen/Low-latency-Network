"""Standalone launcher for the controlled local UDP Echo and TCP Throughput servers.

Useful when you want to test the monitoring probes manually from a separate
terminal or demonstrate client-server socket programming in an interview.

Usage:
    python backend/test_servers.py
    python backend/test_servers.py --udp-port 9999 --tcp-port 9998
"""

from __future__ import annotations

import argparse
import logging
import signal
import sys
import time
from pathlib import Path

# Allow running directly via `python backend/test_servers.py` from project root.
BACKEND_DIR = Path(__file__).resolve().parent
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from throughput import TCPThroughputServer
from udp_monitor import UDPEchoServer


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Run controlled local UDP Echo and TCP Throughput sink servers."
    )
    parser.add_argument("--host", default="127.0.0.1", help="Bind IP address (default: 127.0.0.1)")
    parser.add_argument("--udp-port", type=int, default=9999, help="UDP echo port (default: 9999)")
    parser.add_argument("--tcp-port", type=int, default=9998, help="TCP throughput port (default: 9998)")
    args = parser.parse_args()

    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
    )

    udp_server = UDPEchoServer(bind_host=args.host, bind_port=args.udp_port)
    tcp_server = TCPThroughputServer(bind_host=args.host, bind_port=args.tcp_port)

    stop_flag = {"stop": False}

    def _handle_signal(_signum: int, _frame: object) -> None:
        stop_flag["stop"] = True

    signal.signal(signal.SIGINT, _handle_signal)
    signal.signal(signal.SIGTERM, _handle_signal)

    try:
        udp_port = udp_server.start()
        tcp_port = tcp_server.start()
        print(f"Controlled test servers running:")
        print(f"  UDP Echo Server       -> {args.host}:{udp_port}")
        print(f"  TCP Throughput Server -> {args.host}:{tcp_port}")
        print("Press Ctrl+C to stop.")
        while not stop_flag["stop"]:
            time.sleep(0.5)
    except OSError as exc:
        print(f"Failed to start test servers: {exc}", file=sys.stderr)
        return 1
    finally:
        udp_server.stop()
        tcp_server.stop()

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
