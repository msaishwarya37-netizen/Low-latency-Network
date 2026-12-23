"""Packet loss detection module.

Sends multiple real network probes (via UDP echo probes, TCP handshake probes,
or system ICMP ping) to a safe configurable target, tracks sent/received/lost
packets, computes loss percentage, and emits warnings when packet loss exceeds
the configured threshold.
"""

from __future__ import annotations

import logging
import time
from dataclasses import dataclass, asdict
from typing import Any, Dict, Optional

from latency_monitor import _icmp_ping_once
from tcp_monitor import check_tcp_connection
from udp_monitor import probe_udp

logger = logging.getLogger(__name__)


@dataclass
class PacketLossResult:
    """Aggregated statistics for a packet loss measurement cycle."""

    target: str
    method: str  # "udp", "tcp", or "icmp"
    packets_sent: int
    packets_received: int
    packets_lost: int
    loss_percent: float
    warning: bool
    warning_threshold_percent: float
    error: Optional[str]
    timestamp: float

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)


def calculate_packet_loss_percent(sent: int, received: int) -> float:
    """Compute packet loss percentage clamped safely to [0.0, 100.0]."""
    if sent <= 0:
        return 100.0
    clamped_received = max(0, min(sent, received))
    lost = sent - clamped_received
    return round((lost / sent) * 100.0, 2)


def measure_packet_loss(
    host: str,
    port: int = 9999,
    probes: int = 10,
    timeout: float = 1.0,
    warning_threshold_percent: float = 5.0,
    method: str = "udp",
) -> PacketLossResult:
    """Send multiple probes and calculate packet loss statistics.

    Supports:
    - ``udp``: Sequence-numbered datagrams to a controlled UDP echo server.
    - ``tcp``: Repeated TCP connection probes to ``host:port``.
    - ``icmp``: Repeated OS ``ping`` probes to ``host``.
    """
    timestamp = time.time()
    probes = max(1, int(probes))
    method = (method or "udp").strip().lower()
    sent = probes
    received = 0
    error: Optional[str] = None

    if method == "udp":
        udp_result = probe_udp(host=host, port=port, count=probes, timeout=timeout)
        sent = udp_result.packets_sent or probes
        received = udp_result.packets_received
        error = udp_result.error
    elif method == "tcp":
        received = 0
        for _ in range(probes):
            res = check_tcp_connection(host=host, port=port, timeout=timeout)
            if res.connected:
                received += 1
            else:
                error = res.error
    elif method == "icmp":
        received = 0
        for _ in range(probes):
            rtt = _icmp_ping_once(host=host, timeout_seconds=timeout)
            if rtt is not None:
                received += 1
            else:
                error = f"ICMP probe lost for {host}"
    else:
        return PacketLossResult(
            target=host,
            method=method,
            packets_sent=0,
            packets_received=0,
            packets_lost=0,
            loss_percent=100.0,
            warning=True,
            warning_threshold_percent=warning_threshold_percent,
            error=f"Unsupported packet loss probe method: {method}",
            timestamp=timestamp,
        )

    lost = max(0, sent - received)
    loss_percent = calculate_packet_loss_percent(sent, received)
    warning = loss_percent >= warning_threshold_percent if warning_threshold_percent == 0 else loss_percent > warning_threshold_percent

    if warning:
        logger.warning(
            "Packet loss warning for %s (%s): %.2f%% (%d/%d lost, threshold %.2f%%)",
            host,
            method,
            loss_percent,
            lost,
            sent,
            warning_threshold_percent,
        )

    if lost == 0:
        error = None

    return PacketLossResult(
        target=host,
        method=method,
        packets_sent=sent,
        packets_received=received,
        packets_lost=lost,
        loss_percent=loss_percent,
        warning=warning,
        warning_threshold_percent=float(warning_threshold_percent),
        error=error,
        timestamp=timestamp,
    )
