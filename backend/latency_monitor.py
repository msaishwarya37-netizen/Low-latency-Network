"""Network latency measurement and spike detection module.

Measures real round-trip latency using either:
- System ICMP ``ping`` (when requested and permitted by OS privileges), or
- High-resolution TCP handshake timing (works without root on Linux/WSL/Windows).

Tracks rolling average, historical minimum, maximum, jitter (mean absolute
difference between consecutive samples), and unusually high latency alerts.
"""

from __future__ import annotations

import logging
import platform
import re
import subprocess
import time
from collections import deque
from dataclasses import dataclass, asdict
from typing import Any, Deque, Dict, List, Optional

from tcp_monitor import check_tcp_connection

logger = logging.getLogger(__name__)

# Matches Linux/macOS: "time=12.3 ms" or "time<1 ms"; Windows: "time=12ms" / "time<1ms"
_PING_TIME_RE = re.compile(r"time[=<]\s*([\d.]+)\s*ms", re.IGNORECASE)


@dataclass
class LatencyResult:
    """Statistics produced by a latency measurement cycle."""

    target: str
    method: str  # "icmp" or "tcp"
    current_ms: Optional[float]
    average_ms: Optional[float]
    min_ms: Optional[float]
    max_ms: Optional[float]
    jitter_ms: Optional[float]
    samples_ms: List[float]
    high_latency_warning: bool
    warning_threshold_ms: float
    error: Optional[str]
    timestamp: float

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)


def _icmp_ping_once(host: str, timeout_seconds: float) -> Optional[float]:
    """Execute a single ICMP echo request via the OS ``ping`` utility.

    Returns RTT in milliseconds on success, or ``None`` if ping fails or is unavailable.
    """
    system = platform.system().lower()
    timeout_int = max(1, int(round(timeout_seconds)))

    if system == "windows":
        cmd = ["ping", "-n", "1", "-w", str(int(max(200, timeout_seconds * 1000))), host]
    else:
        cmd = ["ping", "-c", "1", "-W", str(timeout_int), host]

    try:
        completed = subprocess.run(
            cmd,
            capture_output=True,
            text=True,
            timeout=timeout_seconds + 1.5,
            check=False,
        )
    except (FileNotFoundError, subprocess.TimeoutExpired, OSError) as exc:
        logger.debug("ICMP ping command unavailable or failed for %s: %s", host, exc)
        return None

    if completed.returncode != 0:
        return None

    match = _PING_TIME_RE.search(completed.stdout or "")
    if not match:
        return None

    try:
        return float(match.group(1))
    except ValueError:
        return None


class LatencyMonitor:
    """Stateful latency analyzer maintaining rolling history and min/max stats."""

    def __init__(self, warning_threshold_ms: float = 100.0, history_size: int = 120) -> None:
        self.warning_threshold_ms = float(warning_threshold_ms)
        self._samples: Deque[float] = deque(maxlen=max(10, history_size))
        self._global_min_ms: Optional[float] = None
        self._global_max_ms: Optional[float] = None

    def reset(self) -> None:
        """Clear accumulated latency statistics."""
        self._samples.clear()
        self._global_min_ms = None
        self._global_max_ms = None

    def record_sample(self, latency_ms: float) -> None:
        """Record a measured RTT value into the rolling statistics window."""
        val = max(0.0, float(latency_ms))
        self._samples.append(val)
        if self._global_min_ms is None or val < self._global_min_ms:
            self._global_min_ms = val
        if self._global_max_ms is None or val > self._global_max_ms:
            self._global_max_ms = val

    def _compute_jitter(self, recent_samples: List[float]) -> Optional[float]:
        """Calculate average absolute variation between consecutive samples."""
        if len(recent_samples) < 2:
            return 0.0 if len(recent_samples) == 1 else None
        diffs = [
            abs(recent_samples[i] - recent_samples[i - 1])
            for i in range(1, len(recent_samples))
        ]
        return round(sum(diffs) / len(diffs), 3)

    def measure(
        self,
        host: str,
        tcp_port: int = 9998,
        probes: int = 3,
        timeout: float = 2.0,
        mode: str = "auto",
    ) -> LatencyResult:
        """Measure latency against ``host`` and update rolling min/max/avg metrics."""
        timestamp = time.time()
        probes = max(1, int(probes))
        mode = (mode or "auto").strip().lower()
        cycle_samples: List[float] = []
        used_method = "tcp"
        last_error: Optional[str] = None

        use_icmp = mode == "icmp"

        if use_icmp:
            used_method = "icmp"
            for _ in range(probes):
                rtt = _icmp_ping_once(host, timeout)
                if rtt is not None:
                    cycle_samples.append(round(rtt, 3))
                    self.record_sample(rtt)
                else:
                    last_error = f"ICMP ping failed or blocked for {host}"
        else:
            used_method = "tcp"
            for _ in range(probes):
                result = check_tcp_connection(host, tcp_port, timeout=timeout)
                if result.connected and result.connect_time_ms is not None:
                    cycle_samples.append(result.connect_time_ms)
                    self.record_sample(result.connect_time_ms)
                else:
                    last_error = result.error

            # In auto mode, fall back to ICMP ping if TCP port is unreachable
            # (e.g. when monitoring a host like 8.8.8.8 without changing TCP_PORT).
            if not cycle_samples and mode == "auto":
                icmp_samples: List[float] = []
                for _ in range(probes):
                    rtt = _icmp_ping_once(host, timeout)
                    if rtt is not None:
                        icmp_samples.append(round(rtt, 3))
                        self.record_sample(rtt)
                if icmp_samples:
                    used_method = "icmp"
                    cycle_samples = icmp_samples
                    last_error = None

        if not cycle_samples:
            avg_ms = (
                round(sum(self._samples) / len(self._samples), 3)
                if self._samples
                else None
            )
            return LatencyResult(
                target=host,
                method=used_method,
                current_ms=None,
                average_ms=avg_ms,
                min_ms=round(self._global_min_ms, 3) if self._global_min_ms is not None else None,
                max_ms=round(self._global_max_ms, 3) if self._global_max_ms is not None else None,
                jitter_ms=None,
                samples_ms=[],
                high_latency_warning=False,
                warning_threshold_ms=self.warning_threshold_ms,
                error=last_error or f"No latency responses received from {host}",
                timestamp=timestamp,
            )

        current_ms = round(sum(cycle_samples) / len(cycle_samples), 3)
        average_ms = round(sum(self._samples) / len(self._samples), 3)
        min_ms = round(self._global_min_ms, 3) if self._global_min_ms is not None else min(cycle_samples)
        max_ms = round(self._global_max_ms, 3) if self._global_max_ms is not None else max(cycle_samples)

        jitter_source = list(self._samples)[-10:]
        jitter_ms = self._compute_jitter(jitter_source)
        high_warning = current_ms > self.warning_threshold_ms

        if high_warning:
            logger.warning(
                "High latency detected for %s: %.2f ms (threshold %.2f ms)",
                host,
                current_ms,
                self.warning_threshold_ms,
            )

        return LatencyResult(
            target=host,
            method=used_method,
            current_ms=current_ms,
            average_ms=average_ms,
            min_ms=min_ms,
            max_ms=max_ms,
            jitter_ms=jitter_ms,
            samples_ms=cycle_samples,
            high_latency_warning=high_warning,
            warning_threshold_ms=self.warning_threshold_ms,
            error=None,
            timestamp=timestamp,
        )
