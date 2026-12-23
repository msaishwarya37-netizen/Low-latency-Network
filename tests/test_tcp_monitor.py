"""Integration tests for tcp_monitor.py."""

from __future__ import annotations

import socket
import sys
from pathlib import Path

BACKEND_DIR = Path(__file__).resolve().parent.parent / "backend"
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from tcp_monitor import check_tcp_connection
from throughput import TCPThroughputServer


def test_tcp_connect_success():
    server = TCPThroughputServer(bind_host="127.0.0.1", bind_port=0)
    port = server.start()
    try:
        res = check_tcp_connection("127.0.0.1", port, timeout=1.0)
        assert res.connected is True
        assert res.connect_time_ms is not None and res.connect_time_ms >= 0.0
        assert res.resolved_ip == "127.0.0.1"
        assert res.error is None
    finally:
        server.stop()


def test_tcp_connect_closed_port_fails_gracefully():
    # Reserve and immediately close a port so nothing is listening on it.
    tmp = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    tmp.bind(("127.0.0.1", 0))
    closed_port = tmp.getsockname()[1]
    tmp.close()

    res = check_tcp_connection("127.0.0.1", closed_port, timeout=0.5)
    assert res.connected is False
    assert res.connect_time_ms is None
    assert res.error is not None


def test_tcp_invalid_host_returns_dns_error():
    res = check_tcp_connection("invalid.nonexistent.localdomain.example", 80, timeout=0.5)
    assert res.connected is False
    assert res.error is not None
    assert "DNS" in res.error
