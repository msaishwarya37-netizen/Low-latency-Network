"""Tests for automated diagnostics.py."""

from __future__ import annotations

import sys
from pathlib import Path

BACKEND_DIR = Path(__file__).resolve().parent.parent / "backend"
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from diagnostics import check_dns_resolution, run_diagnostics
from throughput import TCPThroughputServer


def test_dns_resolution_localhost():
    res = check_dns_resolution("localhost")
    assert res.resolved is True
    assert len(res.ip_addresses) >= 1
    assert res.resolution_time_ms is not None


def test_dns_resolution_invalid_hostname():
    res = check_dns_resolution("no-such-host.invalid.example")
    assert res.resolved is False
    assert res.error is not None


def test_run_diagnostics_writes_log_and_detects_open_port(tmp_path):
    server = TCPThroughputServer(bind_host="127.0.0.1", bind_port=0)
    port = server.start()
    try:
        report = run_diagnostics(
            target_host="127.0.0.1",
            dns_check_host="localhost",
            ports=[port],
            timeout=1.0,
            log_dir=str(tmp_path),
        )
        assert report["reachable"] is True
        assert report["overall_status"] == "HEALTHY"
        assert port in report["open_ports"]
        assert (tmp_path / "diagnostics.log").is_file()
        assert (tmp_path / "last_diagnostics.json").is_file()
    finally:
        server.stop()
