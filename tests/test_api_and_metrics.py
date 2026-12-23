"""End-to-end API and Prometheus /metrics tests for backend/app.py."""

from __future__ import annotations

import sys
from pathlib import Path

import pytest

BACKEND_DIR = Path(__file__).resolve().parent.parent / "backend"
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from app import create_app
from config import MonitorConfig
from throughput import TCPThroughputServer
from udp_monitor import UDPEchoServer


REQUIRED_PROMETHEUS_METRICS = [
    "network_latency_ms",
    "network_packet_loss_percent",
    "network_throughput_mbps",
    "network_tcp_connection_status",
    "network_udp_connection_status",
    "network_availability",
    "network_response_time_ms",
]


@pytest.fixture
def test_client(tmp_path):
    udp_srv = UDPEchoServer(bind_host="127.0.0.1", bind_port=0)
    tcp_srv = TCPThroughputServer(bind_host="127.0.0.1", bind_port=0)
    udp_port = udp_srv.start()
    tcp_port = tcp_srv.start()

    cfg = MonitorConfig(
        target_host="127.0.0.1",
        dns_check_host="localhost",
        tcp_port=tcp_port,
        udp_target_host="127.0.0.1",
        udp_port=udp_port,
        throughput_target_host="127.0.0.1",
        throughput_port=tcp_port,
        auto_start_test_servers=False,
        auto_start_monitoring=False,
        throughput_bytes=65536,
        udp_probes=4,
        latency_probes_per_cycle=2,
        diagnostic_ports=[tcp_port],
        log_dir=str(tmp_path),
    )

    app = create_app(config=cfg, auto_start=False)
    monitor = app.config["MONITOR"]
    client = app.test_client()
    try:
        yield client, monitor
    finally:
        monitor.shutdown()
        udp_srv.stop()
        tcp_srv.stop()


def test_health_and_status_endpoints(test_client):
    client, _ = test_client
    resp = client.get("/api/health")
    assert resp.status_code == 200
    assert resp.get_json()["status"] == "ok"

    status_resp = client.get("/api/status")
    assert status_resp.status_code == 200
    assert "running" in status_resp.get_json()


def test_refresh_and_prometheus_metrics_export(test_client):
    client, _ = test_client

    refresh_resp = client.post("/api/monitoring/refresh")
    assert refresh_resp.status_code == 200
    data = refresh_resp.get_json()
    assert data["ok"] is True
    assert data["latest"]["tcp"]["connected"] is True
    assert data["latest"]["udp"]["connected"] is True
    assert data["latest"]["throughput"]["success"] is True

    metrics_resp = client.get("/metrics")
    assert metrics_resp.status_code == 200
    body = metrics_resp.get_data(as_text=True)
    for metric_name in REQUIRED_PROMETHEUS_METRICS:
        assert metric_name in body, f"Missing Prometheus metric: {metric_name}"


def test_start_stop_monitoring_endpoints(test_client):
    client, _ = test_client

    start_resp = client.post("/api/monitoring/start")
    assert start_resp.status_code == 200
    assert start_resp.get_json()["running"] is True

    stop_resp = client.post("/api/monitoring/stop")
    assert stop_resp.status_code == 200
    assert stop_resp.get_json()["running"] is False


def test_config_validation_and_update(test_client):
    client, _ = test_client

    bad_resp = client.post("/api/config", json={"tcp_port": 99999})
    assert bad_resp.status_code == 400
    assert bad_resp.get_json()["ok"] is False

    good_resp = client.post("/api/config", json={"latency_warning_ms": 75.5})
    assert good_resp.status_code == 200
    assert good_resp.get_json()["config"]["latency_warning_ms"] == 75.5


def test_diagnostics_and_logs_endpoints(test_client):
    client, _ = test_client

    diag_resp = client.post("/api/diagnostics/run")
    assert diag_resp.status_code == 200
    assert diag_resp.get_json()["report"]["overall_status"] == "HEALTHY"

    logs_resp = client.get("/api/logs?limit=20&level=ALL")
    assert logs_resp.status_code == 200
    assert logs_resp.get_json()["ok"] is True
