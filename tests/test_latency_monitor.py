"""Unit and integration tests for latency_monitor.py."""

from __future__ import annotations

import sys
from pathlib import Path

BACKEND_DIR = Path(__file__).resolve().parent.parent / "backend"
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from latency_monitor import LatencyMonitor
from throughput import TCPThroughputServer


def test_latency_rolling_stats_and_high_latency_warning():
    monitor = LatencyMonitor(warning_threshold_ms=50.0, history_size=10)
    monitor.record_sample(10.0)
    monitor.record_sample(20.0)
    monitor.record_sample(30.0)

    assert monitor._global_min_ms == 10.0
    assert monitor._global_max_ms == 30.0
    assert monitor._compute_jitter([10.0, 20.0, 30.0]) == 10.0


def test_latency_measure_against_local_tcp_server():
    server = TCPThroughputServer(bind_host="127.0.0.1", bind_port=0)
    port = server.start()
    try:
        monitor = LatencyMonitor(warning_threshold_ms=500.0)
        result = monitor.measure(
            host="127.0.0.1",
            tcp_port=port,
            probes=3,
            timeout=1.0,
            mode="tcp",
        )
        assert result.error is None
        assert result.method == "tcp"
        assert result.current_ms is not None and result.current_ms >= 0.0
        assert result.average_ms is not None
        assert result.min_ms is not None and result.max_ms is not None
        assert result.min_ms <= result.current_ms <= result.max_ms
        assert len(result.samples_ms) == 3
        assert result.high_latency_warning is False
    finally:
        server.stop()


def test_latency_high_warning_triggers():
    server = TCPThroughputServer(bind_host="127.0.0.1", bind_port=0)
    port = server.start()
    try:
        # Impossible 0.0001 ms threshold guarantees warning triggers on real RTT.
        monitor = LatencyMonitor(warning_threshold_ms=0.0001)
        result = monitor.measure(
            host="127.0.0.1",
            tcp_port=port,
            probes=2,
            timeout=1.0,
            mode="tcp",
        )
        assert result.current_ms is not None
        assert result.high_latency_warning is True
    finally:
        server.stop()


def test_latency_handles_unreachable_port_gracefully():
    monitor = LatencyMonitor(warning_threshold_ms=100.0)
    result = monitor.measure(
        host="127.0.0.1",
        tcp_port=1,  # Closed privileged port on localhost
        probes=1,
        timeout=0.3,
        mode="tcp",
    )
    assert result.current_ms is None
    assert result.error is not None
