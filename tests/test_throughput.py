"""Unit and integration tests for throughput.py."""

from __future__ import annotations

import socket
import sys
from pathlib import Path

BACKEND_DIR = Path(__file__).resolve().parent.parent / "backend"
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from throughput import TCPThroughputServer, calculate_throughput, measure_tcp_throughput


def test_calculate_throughput_units():
    # 1 MiB transferred in 1 second -> 1024 KB/s, 1 MB/s, ~8.3886 Mbps
    rates = calculate_throughput(1024 * 1024, 1.0)
    assert rates["kbps"] == 1024.0
    assert rates["mbs"] == 1.0
    assert round(rates["mbps"], 4) == 8.3886


def test_calculate_throughput_handles_zero_duration():
    rates = calculate_throughput(1024, 0.0)
    assert rates == {"kbps": 0.0, "mbs": 0.0, "mbps": 0.0}


def test_measure_tcp_throughput_against_controlled_server():
    server = TCPThroughputServer(bind_host="127.0.0.1", bind_port=0)
    port = server.start()
    try:
        res = measure_tcp_throughput(
            host="127.0.0.1",
            port=port,
            total_bytes=262144,  # 256 KB
            timeout=3.0,
        )
        assert res.success is True
        assert res.bytes_transferred == 262144
        assert res.duration_seconds > 0
        assert res.throughput_kbps > 0
        assert res.throughput_mbs > 0
        assert res.throughput_mbps > 0
        assert res.error is None
    finally:
        server.stop()


def test_measure_tcp_throughput_closed_port_graceful():
    tmp = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    tmp.bind(("127.0.0.1", 0))
    closed_port = tmp.getsockname()[1]
    tmp.close()

    res = measure_tcp_throughput("127.0.0.1", closed_port, total_bytes=16384, timeout=0.5)
    assert res.success is False
    assert res.throughput_mbps == 0.0
    assert res.error is not None
