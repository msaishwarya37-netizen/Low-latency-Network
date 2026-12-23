"""Central threaded network monitoring orchestrator and Prometheus exporter.

Coordinates all probe modules (latency, packet loss, TCP, UDP, throughput,
automated diagnostics), stores rolling history for the web UI, exports
Prometheus metrics in real time, and optionally manages local controlled test
servers for safe offline/localhost execution.
"""

from __future__ import annotations

import logging
import threading
import time
from collections import deque
from logging.handlers import RotatingFileHandler
from pathlib import Path
from typing import Any, Deque, Dict, List, Optional

from prometheus_client import Counter, Gauge

from config import MonitorConfig
from diagnostics import run_diagnostics
from latency_monitor import LatencyMonitor
from packet_loss import measure_packet_loss
from tcp_monitor import check_tcp_connection
from throughput import TCPThroughputServer, measure_tcp_throughput
from udp_monitor import UDPEchoServer, probe_udp

logger = logging.getLogger(__name__)


# ---------------------------------------------------------------------------
# Prometheus Metrics (required names exposed at http://localhost:8000/metrics)
# ---------------------------------------------------------------------------
PROM_LATENCY_MS = Gauge(
    "network_latency_ms",
    "Current network latency in milliseconds.",
    ["target"],
)
PROM_LATENCY_AVG_MS = Gauge(
    "network_latency_avg_ms",
    "Rolling average network latency in milliseconds.",
    ["target"],
)
PROM_LATENCY_MIN_MS = Gauge(
    "network_latency_min_ms",
    "Minimum observed network latency in milliseconds.",
    ["target"],
)
PROM_LATENCY_MAX_MS = Gauge(
    "network_latency_max_ms",
    "Maximum observed network latency in milliseconds.",
    ["target"],
)
PROM_JITTER_MS = Gauge(
    "network_jitter_ms",
    "Network latency jitter in milliseconds.",
    ["target"],
)
PROM_PACKET_LOSS_PERCENT = Gauge(
    "network_packet_loss_percent",
    "Measured network packet loss percentage (0-100).",
    ["target"],
)
PROM_THROUGHPUT_MBPS = Gauge(
    "network_throughput_mbps",
    "Measured TCP network throughput in megabits per second (Mbps).",
    ["target"],
)
PROM_THROUGHPUT_KBPS = Gauge(
    "network_throughput_kbps",
    "Measured TCP network throughput in kilobytes per second (KB/s).",
    ["target"],
)
PROM_THROUGHPUT_MBS = Gauge(
    "network_throughput_mbs",
    "Measured TCP network throughput in megabytes per second (MB/s).",
    ["target"],
)
PROM_TCP_STATUS = Gauge(
    "network_tcp_connection_status",
    "TCP connectivity status (1 = connected, 0 = disconnected).",
    ["target"],
)
PROM_UDP_STATUS = Gauge(
    "network_udp_connection_status",
    "UDP connectivity status (1 = responding, 0 = unreachable).",
    ["target"],
)
PROM_AVAILABILITY = Gauge(
    "network_availability",
    "Overall network target availability (1 = available, 0 = unavailable).",
    ["target"],
)
PROM_AVAILABILITY_PERCENT = Gauge(
    "network_availability_percent",
    "Cumulative availability percentage across monitoring cycles.",
    ["target"],
)
PROM_RESPONSE_TIME_MS = Gauge(
    "network_response_time_ms",
    "Primary measured network response time in milliseconds.",
    ["target"],
)
PROM_ERRORS_TOTAL = Counter(
    "network_errors_total",
    "Total count of detected network monitoring errors grouped by type.",
    ["type"],
)

_TARGET_GAUGES = (
    PROM_LATENCY_MS,
    PROM_LATENCY_AVG_MS,
    PROM_LATENCY_MIN_MS,
    PROM_LATENCY_MAX_MS,
    PROM_JITTER_MS,
    PROM_PACKET_LOSS_PERCENT,
    PROM_THROUGHPUT_MBPS,
    PROM_THROUGHPUT_KBPS,
    PROM_THROUGHPUT_MBS,
    PROM_TCP_STATUS,
    PROM_UDP_STATUS,
    PROM_AVAILABILITY,
    PROM_AVAILABILITY_PERCENT,
    PROM_RESPONSE_TIME_MS,
)


def configure_logging(log_dir: str, log_level: str = "INFO") -> None:
    """Attach a rotating file handler writing to ``logs/monitor.log``."""
    root_logger = logging.getLogger()
    level = getattr(logging, (log_level or "INFO").upper(), logging.INFO)
    root_logger.setLevel(level)

    formatter = logging.Formatter(
        "%(asctime)s [%(levelname)s] %(name)s: %(message)s",
        datefmt="%Y-%m-%d %H:%M:%S",
    )

    # Avoid adding duplicate console handlers on repeated setup.
    if not any(isinstance(h, logging.StreamHandler) and not isinstance(h, RotatingFileHandler) for h in root_logger.handlers):
        console = logging.StreamHandler()
        console.setFormatter(formatter)
        root_logger.addHandler(console)

    try:
        path = Path(log_dir)
        path.mkdir(parents=True, exist_ok=True)
        log_file = str(path / "monitor.log")
        already_attached = any(
            isinstance(h, RotatingFileHandler) and getattr(h, "baseFilename", "") == str(Path(log_file).resolve())
            for h in root_logger.handlers
        )
        if not already_attached:
            file_handler = RotatingFileHandler(
                log_file,
                maxBytes=2 * 1024 * 1024,
                backupCount=3,
                encoding="utf-8",
            )
            file_handler.setFormatter(formatter)
            root_logger.addHandler(file_handler)
    except OSError as exc:
        logger.warning("Could not initialize file logging in %s: %s", log_dir, exc)


class NetworkMonitor:
    """Coordinates periodic real-time network monitoring in a background thread."""

    def __init__(self, config: Optional[MonitorConfig] = None) -> None:
        self.config = config or MonitorConfig.from_env()
        configure_logging(self.config.log_dir, self.config.log_level)

        self._lock = threading.RLock()
        self._stop_event = threading.Event()
        self._refresh_event = threading.Event()
        self._thread: Optional[threading.Thread] = None

        self._udp_server: Optional[UDPEchoServer] = None
        self._tcp_server: Optional[TCPThroughputServer] = None

        self._latency_monitor = LatencyMonitor(
            warning_threshold_ms=self.config.latency_warning_ms,
            history_size=self.config.history_max_points,
        )
        self._history: Deque[Dict[str, Any]] = deque(maxlen=self.config.history_max_points)
        self._last_snapshot: Optional[Dict[str, Any]] = None
        self._last_diagnostics: Optional[Dict[str, Any]] = None
        self._last_error: Optional[str] = None
        self._last_target_label: Optional[str] = None

        self._cycles_completed = 0
        self._available_cycles = 0
        self._started_at: Optional[float] = None
        self._error_counts: Dict[str, int] = {
            "latency": 0,
            "packet_loss": 0,
            "tcp": 0,
            "udp": 0,
            "throughput": 0,
            "dns": 0,
        }
        self._last_throughput: Optional[Dict[str, Any]] = None

    @property
    def is_running(self) -> bool:
        with self._lock:
            return self._thread is not None and self._thread.is_alive()

    def start_test_servers(self) -> None:
        """Start built-in controlled UDP echo and TCP throughput servers if enabled."""
        if not self.config.auto_start_test_servers:
            return

        if self._udp_server is None:
            try:
                udp_srv = UDPEchoServer(
                    bind_host=self.config.udp_echo_bind_host,
                    bind_port=self.config.udp_echo_port,
                )
                udp_srv.start()
                self._udp_server = udp_srv
            except OSError as exc:
                logger.warning(
                    "Could not start built-in UDP echo server on %s:%d (%s). Continuing without it.",
                    self.config.udp_echo_bind_host,
                    self.config.udp_echo_port,
                    exc,
                )

        if self._tcp_server is None:
            try:
                tcp_srv = TCPThroughputServer(
                    bind_host=self.config.tcp_sink_bind_host,
                    bind_port=self.config.tcp_sink_port,
                )
                tcp_srv.start()
                self._tcp_server = tcp_srv
            except OSError as exc:
                logger.warning(
                    "Could not start built-in TCP throughput server on %s:%d (%s). Continuing without it.",
                    self.config.tcp_sink_bind_host,
                    self.config.tcp_sink_port,
                    exc,
                )

    def stop_test_servers(self) -> None:
        """Stop built-in controlled test servers gracefully."""
        if self._udp_server is not None:
            self._udp_server.stop()
            self._udp_server = None
        if self._tcp_server is not None:
            self._tcp_server.stop()
            self._tcp_server = None

    def start(self) -> bool:
        """Start background monitoring loop. Returns True if newly started."""
        with self._lock:
            if self._thread is not None and self._thread.is_alive():
                return False
            self.start_test_servers()
            self._stop_event.clear()
            self._refresh_event.clear()
            self._started_at = time.time()
            self._thread = threading.Thread(
                target=self._run_loop,
                name="network-monitor-loop",
                daemon=True,
            )
            self._thread.start()
            logger.info(
                "Network monitoring started (target=%s, interval=%.1fs).",
                self.config.target_host,
                self.config.monitor_interval_seconds,
            )
            return True

    def stop(self) -> bool:
        """Stop background monitoring loop without crashing in-flight probes."""
        with self._lock:
            thread = self._thread
            if thread is None or not thread.is_alive():
                self._thread = None
                return False
            self._stop_event.set()
            self._refresh_event.set()

        thread.join(timeout=5.0)
        with self._lock:
            self._thread = None
        logger.info("Network monitoring stopped.")
        return True

    def shutdown(self) -> None:
        """Full shutdown for process exit: stop loop and local test servers."""
        self.stop()
        self.stop_test_servers()

    def trigger_refresh(self) -> Dict[str, Any]:
        """Execute an immediate monitoring cycle and wake the background loop."""
        snapshot = self.collect_once()
        self._refresh_event.set()
        return snapshot

    def _increment_error(self, error_type: str) -> None:
        self._error_counts[error_type] = self._error_counts.get(error_type, 0) + 1
        PROM_ERRORS_TOTAL.labels(type=error_type).inc()

    def _run_loop(self) -> None:
        while not self._stop_event.is_set():
            try:
                self.collect_once()
            except Exception as exc:  # noqa: BLE001 — monitoring loop must never die
                logger.exception("Unexpected error during monitoring cycle: %s", exc)
                with self._lock:
                    self._last_error = str(exc)

            interval = self.config.monitor_interval_seconds
            # Wait allows instant stop or refresh instead of sleeping blindly.
            self._refresh_event.wait(timeout=interval)
            self._refresh_event.clear()

    def _choose_packet_loss_method(self, cfg: MonitorConfig) -> str:
        """Choose UDP when targeting the controlled echo server, else TCP."""
        if cfg.udp_target_host == cfg.target_host:
            return "udp"
        return "tcp"

    def collect_once(self) -> Dict[str, Any]:
        """Run one complete measurement cycle and update Prometheus metrics."""
        with self._lock:
            cfg_snapshot = MonitorConfig(**self.config.to_public_dict())
            self._latency_monitor.warning_threshold_ms = cfg_snapshot.latency_warning_ms
            cycle_num = self._cycles_completed + 1

        # 1. TCP Connectivity check
        tcp_result = check_tcp_connection(
            host=cfg_snapshot.target_host,
            port=cfg_snapshot.tcp_port,
            timeout=cfg_snapshot.probe_timeout_seconds,
        )

        # 2. Latency measurement
        latency_result = self._latency_monitor.measure(
            host=cfg_snapshot.target_host,
            tcp_port=cfg_snapshot.tcp_port,
            probes=cfg_snapshot.latency_probes_per_cycle,
            timeout=cfg_snapshot.probe_timeout_seconds,
            mode=cfg_snapshot.latency_mode,
        )

        # 3. UDP sequence-numbered connectivity & echo probe
        udp_result = probe_udp(
            host=cfg_snapshot.udp_target_host,
            port=cfg_snapshot.udp_port,
            count=cfg_snapshot.udp_probes,
            timeout=min(1.0, cfg_snapshot.probe_timeout_seconds),
        )

        # 4. Packet loss calculation (reuse UDP probe stats when targeting same host!)
        if cfg_snapshot.udp_target_host == cfg_snapshot.target_host:
            lost = udp_result.packets_lost
            sent = udp_result.packets_sent
            received = udp_result.packets_received
            loss_pct = udp_result.packet_loss_percent
            loss_warn = (
                loss_pct >= cfg_snapshot.packet_loss_warning_percent
                if cfg_snapshot.packet_loss_warning_percent == 0
                else loss_pct > cfg_snapshot.packet_loss_warning_percent
            )
            packet_loss_dict: Dict[str, Any] = {
                "target": cfg_snapshot.udp_target_host,
                "method": "udp",
                "packets_sent": sent,
                "packets_received": received,
                "packets_lost": lost,
                "loss_percent": loss_pct,
                "warning": loss_warn,
                "warning_threshold_percent": cfg_snapshot.packet_loss_warning_percent,
                "error": udp_result.error,
                "timestamp": udp_result.timestamp,
            }
        else:
            pl_res = measure_packet_loss(
                host=cfg_snapshot.target_host,
                port=cfg_snapshot.tcp_port,
                probes=cfg_snapshot.packet_loss_probes,
                timeout=cfg_snapshot.probe_timeout_seconds,
                warning_threshold_percent=cfg_snapshot.packet_loss_warning_percent,
                method=self._choose_packet_loss_method(cfg_snapshot),
            )
            packet_loss_dict = pl_res.to_dict()

        # 5. Controlled TCP throughput measurement
        run_throughput = (
            cycle_num == 1
            or (cycle_num % max(1, cfg_snapshot.throughput_interval_cycles) == 0)
            or self._last_throughput is None
        )
        if run_throughput:
            tp_result = measure_tcp_throughput(
                host=cfg_snapshot.throughput_target_host,
                port=cfg_snapshot.throughput_port,
                total_bytes=cfg_snapshot.throughput_bytes,
                timeout=max(2.0, cfg_snapshot.probe_timeout_seconds),
            )
            throughput_dict = tp_result.to_dict()
        else:
            throughput_dict = dict(self._last_throughput or {})

        # 6. Derive overall availability & primary response time
        available = bool(tcp_result.connected or udp_result.connected or latency_result.current_ms is not None)
        response_time_ms = (
            latency_result.current_ms
            if latency_result.current_ms is not None
            else (tcp_result.connect_time_ms if tcp_result.connect_time_ms is not None else udp_result.avg_rtt_ms)
        )

        # Build warning / alert list
        alerts: List[str] = []
        if latency_result.high_latency_warning and latency_result.current_ms is not None:
            alerts.append(
                f"High latency: {latency_result.current_ms:.2f} ms exceeds {cfg_snapshot.latency_warning_ms:.1f} ms"
            )
        if packet_loss_dict.get("warning"):
            alerts.append(
                f"High packet loss: {packet_loss_dict['loss_percent']:.1f}% exceeds {cfg_snapshot.packet_loss_warning_percent:.1f}%"
            )
        if not tcp_result.connected:
            alerts.append(tcp_result.error or f"TCP {cfg_snapshot.target_host}:{cfg_snapshot.tcp_port} unreachable")
        if not udp_result.connected:
            alerts.append(udp_result.error or f"UDP {cfg_snapshot.udp_target_host}:{cfg_snapshot.udp_port} unreachable")
        if not throughput_dict.get("success", False):
            alerts.append(throughput_dict.get("error") or "Throughput measurement failed")

        timestamp = time.time()
        timestamp_iso = time.strftime("%H:%M:%S", time.localtime(timestamp))

        with self._lock:
            self._cycles_completed += 1
            if available:
                self._available_cycles += 1
            availability_percent = round(
                (self._available_cycles / self._cycles_completed) * 100.0, 2
            )
            self._last_throughput = throughput_dict

            # Record Prometheus error counters
            if not tcp_result.connected:
                self._increment_error("tcp")
            if not udp_result.connected:
                self._increment_error("udp")
            if latency_result.current_ms is None:
                self._increment_error("latency")
            if packet_loss_dict.get("warning"):
                self._increment_error("packet_loss")
            if not throughput_dict.get("success", False):
                self._increment_error("throughput")
            if any("DNS resolution failed" in str(a) for a in alerts):
                self._increment_error("dns")

            # Clean stale target labels when target changes dynamically
            target = cfg_snapshot.target_host
            if self._last_target_label is not None and self._last_target_label != target:
                for gauge in _TARGET_GAUGES:
                    gauge.clear()
            self._last_target_label = target

            # Update Prometheus Gauges
            PROM_LATENCY_MS.labels(target=target).set(
                latency_result.current_ms if latency_result.current_ms is not None else 0.0
            )
            PROM_LATENCY_AVG_MS.labels(target=target).set(
                latency_result.average_ms if latency_result.average_ms is not None else 0.0
            )
            PROM_LATENCY_MIN_MS.labels(target=target).set(
                latency_result.min_ms if latency_result.min_ms is not None else 0.0
            )
            PROM_LATENCY_MAX_MS.labels(target=target).set(
                latency_result.max_ms if latency_result.max_ms is not None else 0.0
            )
            PROM_JITTER_MS.labels(target=target).set(
                latency_result.jitter_ms if latency_result.jitter_ms is not None else 0.0
            )
            PROM_PACKET_LOSS_PERCENT.labels(target=target).set(
                float(packet_loss_dict.get("loss_percent", 0.0))
            )
            PROM_THROUGHPUT_MBPS.labels(target=target).set(
                float(throughput_dict.get("throughput_mbps", 0.0))
            )
            PROM_THROUGHPUT_KBPS.labels(target=target).set(
                float(throughput_dict.get("throughput_kbps", 0.0))
            )
            PROM_THROUGHPUT_MBS.labels(target=target).set(
                float(throughput_dict.get("throughput_mbs", 0.0))
            )
            PROM_TCP_STATUS.labels(target=target).set(1.0 if tcp_result.connected else 0.0)
            PROM_UDP_STATUS.labels(target=target).set(1.0 if udp_result.connected else 0.0)
            PROM_AVAILABILITY.labels(target=target).set(1.0 if available else 0.0)
            PROM_AVAILABILITY_PERCENT.labels(target=target).set(availability_percent)
            PROM_RESPONSE_TIME_MS.labels(target=target).set(
                response_time_ms if response_time_ms is not None else 0.0
            )

            history_point = {
                "timestamp": timestamp,
                "label": timestamp_iso,
                "latency_ms": latency_result.current_ms,
                "latency_avg_ms": latency_result.average_ms,
                "response_time_ms": response_time_ms,
                "packet_loss_percent": packet_loss_dict.get("loss_percent", 0.0),
                "throughput_mbps": throughput_dict.get("throughput_mbps", 0.0),
                "tcp_up": tcp_result.connected,
                "udp_up": udp_result.connected,
                "available": available,
            }
            self._history.append(history_point)

            snapshot: Dict[str, Any] = {
                "timestamp": timestamp,
                "timestamp_iso": time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(timestamp)),
                "cycle": self._cycles_completed,
                "target_host": target,
                "available": available,
                "availability_percent": availability_percent,
                "response_time_ms": response_time_ms,
                "latency": latency_result.to_dict(),
                "packet_loss": packet_loss_dict,
                "tcp": tcp_result.to_dict(),
                "udp": udp_result.to_dict(),
                "throughput": throughput_dict,
                "errors": dict(self._error_counts),
                "alerts": alerts,
            }
            self._last_snapshot = snapshot
            self._last_error = alerts[0] if alerts else None

            if alerts:
                logger.warning("Cycle %d alerts: %s", self._cycles_completed, " | ".join(alerts))
            else:
                logger.info(
                    "Cycle %d OK | target=%s latency=%.2fms loss=%.1f%% tcp=UP udp=UP tp=%.2f Mbps",
                    self._cycles_completed,
                    target,
                    latency_result.current_ms or 0.0,
                    packet_loss_dict.get("loss_percent", 0.0),
                    throughput_dict.get("throughput_mbps", 0.0),
                )

            return snapshot

    def execute_diagnostics(self) -> Dict[str, Any]:
        """Run automated diagnostics suite and store the latest report."""
        with self._lock:
            cfg = self.config
            target_host = cfg.target_host
            dns_host = cfg.dns_check_host
            ports = list(cfg.diagnostic_ports)
            timeout = cfg.probe_timeout_seconds
            log_dir = cfg.log_dir

        report = run_diagnostics(
            target_host=target_host,
            dns_check_host=dns_host,
            ports=ports,
            timeout=timeout,
            log_dir=log_dir,
        )
        with self._lock:
            self._last_diagnostics = report
            if not report.get("dns_check", {}).get("resolved", True):
                self._increment_error("dns")
        return report

    def get_status(self) -> Dict[str, Any]:
        """Return monitoring service runtime state."""
        with self._lock:
            uptime = (
                round(time.time() - self._started_at, 1)
                if self._started_at and self.is_running
                else 0.0
            )
            return {
                "running": self.is_running,
                "uptime_seconds": uptime,
                "cycles_completed": self._cycles_completed,
                "last_error": self._last_error,
                "target_host": self.config.target_host,
                "udp_echo_server_running": self._udp_server.is_running if self._udp_server else False,
                "tcp_sink_server_running": self._tcp_server.is_running if self._tcp_server else False,
                "config": self.config.to_public_dict(),
            }

    def get_metrics_payload(self) -> Dict[str, Any]:
        """Return latest snapshot, history series, diagnostics, and status for UI."""
        with self._lock:
            return {
                "running": self.is_running,
                "cycles_completed": self._cycles_completed,
                "latest": self._last_snapshot,
                "history": list(self._history),
                "diagnostics": self._last_diagnostics,
                "error_counts": dict(self._error_counts),
                "config": self.config.to_public_dict(),
            }

    def update_config(self, updates: Dict[str, Any]) -> Dict[str, Any]:
        """Validate and apply runtime configuration updates safely."""
        with self._lock:
            previous_target = self.config.target_host
            ok, message = self.config.apply_updates(updates)
            if ok:
                self._latency_monitor.warning_threshold_ms = self.config.latency_warning_ms
                if self.config.target_host != previous_target:
                    self._latency_monitor.reset()
                    self._history.clear()
                    self._cycles_completed = 0
                    self._available_cycles = 0
                logger.info("Configuration updated: %s", self.config.to_public_dict())
            return {"ok": ok, "message": message, "config": self.config.to_public_dict()}

    def get_recent_logs(self, limit: int = 80, level: str = "ALL") -> List[str]:
        """Read recent entries from ``monitor.log`` and ``diagnostics.log``."""
        limit = max(1, min(500, int(limit)))
        level_filter = (level or "ALL").upper()
        log_dir = Path(self.config.log_dir)
        lines: List[str] = []

        for filename in ("monitor.log", "diagnostics.log"):
            fpath = log_dir / filename
            if not fpath.is_file():
                continue
            try:
                content = fpath.read_text(encoding="utf-8", errors="replace").splitlines()
                tag = "[DIAG]" if filename == "diagnostics.log" else "[MON]"
                for raw in content[-limit:]:
                    if level_filter != "ALL" and f"[{level_filter}]" not in raw:
                        continue
                    lines.append(f"{tag} {raw}")
            except OSError:
                continue

        # Sort lexicographically by embedded timestamp (after the short prefix tag).
        lines.sort(key=lambda s: s.split(" ", 1)[1] if " " in s else s)
        return lines[-limit:]
