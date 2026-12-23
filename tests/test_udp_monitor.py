"""Integration tests for udp_monitor.py."""

from __future__ import annotations

import socket
import sys
from pathlib import Path

BACKEND_DIR = Path(__file__).resolve().parent.parent / "backend"
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from udp_monitor import UDPEchoServer, probe_udp


def test_udp_probe_with_echo_server():
    server = UDPEchoServer(bind_host="127.0.0.1", bind_port=0)
    port = server.start()
    try:
        res = probe_udp("127.0.0.1", port, count=8, timeout=0.5)
        assert res.connected is True
        assert res.packets_sent == 8
        assert res.packets_received == 8
        assert res.packets_lost == 0
        assert res.missing_sequences == []
        assert res.packet_loss_percent == 0.0
        assert res.avg_rtt_ms is not None and res.avg_rtt_ms >= 0.0
        assert res.error is None
        assert server.packets_echoed == 8
    finally:
        server.stop()


def test_udp_probe_detects_missing_responses_on_closed_port():
    tmp = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    tmp.bind(("127.0.0.1", 0))
    closed_port = tmp.getsockname()[1]
    tmp.close()

    res = probe_udp("127.0.0.1", closed_port, count=3, timeout=0.25)
    assert res.connected is False
    assert res.packets_received == 0
    assert res.packets_lost == 3
    assert res.missing_sequences == [1, 2, 3]
    assert res.packet_loss_percent == 100.0
    assert res.error is not None
