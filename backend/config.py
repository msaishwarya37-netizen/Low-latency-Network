"""Centralized configuration management with safe defaults and validation.

Loads settings from environment variables (and an optional `.env` file in the
project root without requiring extra third-party dependencies).
"""

from __future__ import annotations

import os
from dataclasses import dataclass, field, asdict
from pathlib import Path
from typing import Any, Dict, List, Tuple


PROJECT_ROOT = Path(__file__).resolve().parent.parent


def _load_dotenv_file(env_path: Path) -> None:
    """Minimal .env parser so the project works with zero extra dependencies."""
    if not env_path.is_file():
        return
    try:
        for raw_line in env_path.read_text(encoding="utf-8").splitlines():
            line = raw_line.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            key, value = line.split("=", 1)
            key = key.strip()
            value = value.strip().strip('"').strip("'")
            if key and key not in os.environ:
                os.environ[key] = value
    except OSError:
        # Non-fatal: continue with system environment / defaults.
        pass


_load_dotenv_file(PROJECT_ROOT / ".env")


def _env_bool(name: str, default: bool) -> bool:
    raw = os.getenv(name)
    if raw is None:
        return default
    return raw.strip().lower() in {"1", "true", "yes", "on"}


def _env_int(name: str, default: int, minimum: int = 1, maximum: int = 65535) -> int:
    raw = os.getenv(name)
    if raw is None:
        return default
    try:
        val = int(raw.strip())
    except ValueError:
        return default
    return max(minimum, min(maximum, val))


def _env_float(name: str, default: float, minimum: float = 0.0) -> float:
    raw = os.getenv(name)
    if raw is None:
        return default
    try:
        val = float(raw.strip())
    except ValueError:
        return default
    return max(minimum, val)


def _env_port_list(name: str, default: List[int]) -> List[int]:
    raw = os.getenv(name)
    if not raw:
        return list(default)
    ports: List[int] = []
    for part in raw.split(","):
        part = part.strip()
        if not part:
            continue
        try:
            port = int(part)
        except ValueError:
            continue
        if 1 <= port <= 65535:
            ports.append(port)
    return ports or list(default)


@dataclass
class MonitorConfig:
    """Validated runtime configuration for the monitoring analyzer."""

    host: str = "0.0.0.0"
    port: int = 8000
    debug: bool = False

    # Target endpoints
    target_host: str = "127.0.0.1"
    dns_check_host: str = "localhost"
    tcp_port: int = 9998
    udp_target_host: str = "127.0.0.1"
    udp_port: int = 9999
    throughput_target_host: str = "127.0.0.1"
    throughput_port: int = 9998

    # Built-in controlled test servers (enabled by default for zero-setup demos)
    auto_start_test_servers: bool = True
    udp_echo_bind_host: str = "127.0.0.1"
    udp_echo_port: int = 9999
    tcp_sink_bind_host: str = "127.0.0.1"
    tcp_sink_port: int = 9998

    # Timing & probe counts
    monitor_interval_seconds: float = 5.0
    probe_timeout_seconds: float = 2.0
    latency_mode: str = "auto"  # auto | tcp | icmp
    latency_probes_per_cycle: int = 3
    packet_loss_probes: int = 10
    udp_probes: int = 10
    throughput_bytes: int = 524288  # 512 KB per test (safe & fast)
    throughput_interval_cycles: int = 1

    # Thresholds & storage
    latency_warning_ms: float = 100.0
    packet_loss_warning_percent: float = 5.0
    history_max_points: int = 120

    # Diagnostics & logging
    log_level: str = "INFO"
    log_dir: str = str(PROJECT_ROOT / "logs")
    diagnostic_ports: List[int] = field(
        default_factory=lambda: [22, 53, 80, 443, 9998, 9999]
    )
    auto_start_monitoring: bool = True

    @classmethod
    def from_env(cls) -> "MonitorConfig":
        log_dir_raw = os.getenv("LOG_DIR", "logs")
        log_dir_path = Path(log_dir_raw)
        if not log_dir_path.is_absolute():
            log_dir_path = PROJECT_ROOT / log_dir_path

        mode = os.getenv("LATENCY_MODE", "auto").strip().lower()
        if mode not in {"auto", "tcp", "icmp"}:
            mode = "auto"

        return cls(
            host=os.getenv("HOST", "0.0.0.0").strip() or "0.0.0.0",
            port=_env_int("PORT", 8000, 1, 65535),
            debug=_env_bool("DEBUG", False),
            target_host=os.getenv("TARGET_HOST", "127.0.0.1").strip() or "127.0.0.1",
            dns_check_host=os.getenv("DNS_CHECK_HOST", "localhost").strip() or "localhost",
            tcp_port=_env_int("TCP_PORT", 9998, 1, 65535),
            udp_target_host=os.getenv("UDP_TARGET_HOST", "127.0.0.1").strip() or "127.0.0.1",
            udp_port=_env_int("UDP_PORT", 9999, 1, 65535),
            throughput_target_host=(
                os.getenv("THROUGHPUT_TARGET_HOST", "127.0.0.1").strip() or "127.0.0.1"
            ),
            throughput_port=_env_int("THROUGHPUT_PORT", 9998, 1, 65535),
            auto_start_test_servers=_env_bool("AUTO_START_TEST_SERVERS", True),
            udp_echo_bind_host=os.getenv("UDP_ECHO_BIND_HOST", "127.0.0.1").strip() or "127.0.0.1",
            udp_echo_port=_env_int("UDP_ECHO_PORT", 9999, 1, 65535),
            tcp_sink_bind_host=os.getenv("TCP_SINK_BIND_HOST", "127.0.0.1").strip() or "127.0.0.1",
            tcp_sink_port=_env_int("TCP_SINK_PORT", 9998, 1, 65535),
            monitor_interval_seconds=_env_float("MONITOR_INTERVAL_SECONDS", 5.0, 1.0),
            probe_timeout_seconds=_env_float("PROBE_TIMEOUT_SECONDS", 2.0, 0.2),
            latency_mode=mode,
            latency_probes_per_cycle=_env_int("LATENCY_PROBES_PER_CYCLE", 3, 1, 20),
            packet_loss_probes=_env_int("PACKET_LOSS_PROBES", 10, 1, 100),
            udp_probes=_env_int("UDP_PROBES", 10, 1, 100),
            throughput_bytes=_env_int("THROUGHPUT_BYTES", 524288, 1024, 50 * 1024 * 1024),
            throughput_interval_cycles=_env_int("THROUGHPUT_INTERVAL_CYCLES", 1, 1, 100),
            latency_warning_ms=_env_float("LATENCY_WARNING_MS", 100.0, 0.1),
            packet_loss_warning_percent=_env_float("PACKET_LOSS_WARNING_PERCENT", 5.0, 0.0),
            history_max_points=_env_int("HISTORY_MAX_POINTS", 120, 10, 10000),
            log_level=os.getenv("LOG_LEVEL", "INFO").strip().upper() or "INFO",
            log_dir=str(log_dir_path),
            diagnostic_ports=_env_port_list(
                "DIAGNOSTIC_PORTS", [22, 53, 80, 443, 9998, 9999]
            ),
            auto_start_monitoring=_env_bool("AUTO_START_MONITORING", True),
        )

    def to_public_dict(self) -> Dict[str, Any]:
        """Return JSON-safe configuration dictionary for the frontend API."""
        return asdict(self)

    def apply_updates(self, updates: Dict[str, Any]) -> Tuple[bool, str]:
        """Safely validate and apply runtime configuration updates from the API."""
        if not isinstance(updates, dict):
            return False, "Configuration payload must be a JSON object."

        if "target_host" in updates:
            val = str(updates["target_host"]).strip()
            if not val or len(val) > 253:
                return False, "target_host must be a non-empty hostname or IP address."
            self.target_host = val

        if "dns_check_host" in updates:
            val = str(updates["dns_check_host"]).strip()
            if not val or len(val) > 253:
                return False, "dns_check_host must be a non-empty hostname."
            self.dns_check_host = val

        if "udp_target_host" in updates:
            val = str(updates["udp_target_host"]).strip()
            if not val or len(val) > 253:
                return False, "udp_target_host must be a non-empty hostname or IP address."
            self.udp_target_host = val

        if "throughput_target_host" in updates:
            val = str(updates["throughput_target_host"]).strip()
            if not val or len(val) > 253:
                return False, "throughput_target_host must be a non-empty hostname or IP address."
            self.throughput_target_host = val

        port_fields = ("tcp_port", "udp_port", "throughput_port")
        for field_name in port_fields:
            if field_name in updates:
                try:
                    p = int(updates[field_name])
                except (TypeError, ValueError):
                    return False, f"{field_name} must be an integer between 1 and 65535."
                if not (1 <= p <= 65535):
                    return False, f"{field_name} must be between 1 and 65535."
                setattr(self, field_name, p)

        if "monitor_interval_seconds" in updates:
            try:
                interval = float(updates["monitor_interval_seconds"])
            except (TypeError, ValueError):
                return False, "monitor_interval_seconds must be a number."
            if not (1.0 <= interval <= 300.0):
                return False, "monitor_interval_seconds must be between 1 and 300 seconds."
            self.monitor_interval_seconds = interval

        if "probe_timeout_seconds" in updates:
            try:
                timeout = float(updates["probe_timeout_seconds"])
            except (TypeError, ValueError):
                return False, "probe_timeout_seconds must be a number."
            if not (0.2 <= timeout <= 30.0):
                return False, "probe_timeout_seconds must be between 0.2 and 30 seconds."
            self.probe_timeout_seconds = timeout

        if "latency_warning_ms" in updates:
            try:
                threshold = float(updates["latency_warning_ms"])
            except (TypeError, ValueError):
                return False, "latency_warning_ms must be a number."
            if threshold <= 0 or threshold > 60000:
                return False, "latency_warning_ms must be between 0.1 and 60000 ms."
            self.latency_warning_ms = threshold

        if "packet_loss_warning_percent" in updates:
            try:
                threshold = float(updates["packet_loss_warning_percent"])
            except (TypeError, ValueError):
                return False, "packet_loss_warning_percent must be a number."
            if not (0.0 <= threshold <= 100.0):
                return False, "packet_loss_warning_percent must be between 0 and 100."
            self.packet_loss_warning_percent = threshold

        if "latency_mode" in updates:
            mode = str(updates["latency_mode"]).strip().lower()
            if mode not in {"auto", "tcp", "icmp"}:
                return False, "latency_mode must be 'auto', 'tcp', or 'icmp'."
            self.latency_mode = mode

        return True, "Configuration updated."
