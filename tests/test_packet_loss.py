"""Unit and integration tests for packet_loss.py."""

from __future__ import annotations

import sys
from pathlib import Path

BACKEND_DIR = Path(__file__).resolve().parent.parent / "backend"
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from packet_loss import calculate_packet_loss_percent, measure_packet_loss
from udp_monitor import UDPEchoServer


def test_packet_loss_calculation_math():
    assert calculate_packet_loss_percent(10, 10) == 0.0
    assert calculate_packet_loss_percent(10, 7) == 30.0
    assert calculate_packet_loss_percent(10, 0) == 100.0
    assert calculate_packet_loss_percent(0, 0) == 100.0
    assert calculate_packet_loss_percent(10, 15) == 0.0  # clamped safely


def test_packet_loss_zero_with_controlled_udp_echo_server():
    server = UDPEchoServer(bind_host="127.0.0.1", bind_port=0)
    port = server.start()
    try:
        res = measure_packet_loss(
            host="127.0.0.1",
            port=port,
            probes=5,
            timeout=0.5,
            warning_threshold_percent=5.0,
            method="udp",
        )
        assert res.packets_sent == 5
        assert res.packets_received == 5
        assert res.packets_lost == 0
        assert res.loss_percent == 0.0
        assert res.warning is False
    finally:
        server.stop()


def test_packet_loss_unsupported_method():
    res = measure_packet_loss(host="127.0.0.1", port=9999, method="invalid")
    assert res.loss_percent == 100.0
    assert res.warning is True
    assert res.error is not None
