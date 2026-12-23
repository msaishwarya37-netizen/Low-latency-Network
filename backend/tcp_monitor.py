
"""TCP connectivity monitoring using raw Python sockets.

Establishes real TCP three-way handshakes to configurable host:port targets,
measures connection establishment time in milliseconds with monotonic clocks,
and cleanly classifies connection errors without raising unhandled exceptions.
"""

from __future__ import annotations

import logging
import socket
import time
from dataclasses import dataclass, asdict
from typing import Any, Dict, Optional

logger = logging.getLogger(__name__)


@dataclass
class TCPCheckResult:
    """Result of a single TCP connectivity probe."""

    target: str
    port: int
    connected: bool
    connect_time_ms: Optional[float]
    resolved_ip: Optional[str]
    error: Optional[str]
    timestamp: float

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)


def check_tcp_connection(
    host: str,
    port: int,
    timeout: float = 2.0,
) -> TCPCheckResult:
    """Attempt a TCP connection to ``host:port`` and measure handshake latency.

    Returns a ``TCPCheckResult`` containing success status, elapsed time in ms,
    resolved IP address, and any error description encountered.
    """
    timestamp = time.time()
    host = (host or "").strip()

    if not host:
        return TCPCheckResult(
            target=host,
            port=port,
            connected=False,
            connect_time_ms=None,
            resolved_ip=None,
            error="Target host is empty.",
            timestamp=timestamp,
        )

    if not (1 <= int(port) <= 65535):
        return TCPCheckResult(
            target=host,
            port=port,
            connected=False,
            connect_time_ms=None,
            resolved_ip=None,
            error=f"Invalid TCP port: {port}",
            timestamp=timestamp,
        )

    resolved_ip: Optional[str] = None
    sock: Optional[socket.socket] = None

    try:
        # Resolve hostname first so DNS errors are clearly separated from TCP failures.
        addr_info = socket.getaddrinfo(host, port, type=socket.SOCK_STREAM)
        family, socktype, proto, _, sockaddr = addr_info[0]
        resolved_ip = sockaddr[0]

        sock = socket.socket(family, socktype, proto)
        sock.settimeout(max(0.1, float(timeout)))

        start = time.perf_counter()
        sock.connect(sockaddr)
        elapsed_ms = (time.perf_counter() - start) * 1000.0

        return TCPCheckResult(
            target=host,
            port=port,
            connected=True,
            connect_time_ms=round(elapsed_ms, 3),
            resolved_ip=resolved_ip,
            error=None,
            timestamp=timestamp,
        )
    except socket.gaierror as exc:
        msg = f"DNS resolution failed for {host}: {exc}"
        logger.warning(msg)
        return TCPCheckResult(
            target=host,
            port=port,
            connected=False,
            connect_time_ms=None,
            resolved_ip=None,
            error=msg,
            timestamp=timestamp,
        )
    except socket.timeout:
        msg = f"TCP connection timed out after {timeout:.1f}s ({host}:{port})"
        logger.warning(msg)
        return TCPCheckResult(
            target=host,
            port=port,
            connected=False,
            connect_time_ms=None,
            resolved_ip=resolved_ip,
            error=msg,
            timestamp=timestamp,
        )
    except ConnectionRefusedError:
        msg = f"TCP connection refused by {host}:{port}"
        logger.warning(msg)
        return TCPCheckResult(
            target=host,
            port=port,
            connected=False,
            connect_time_ms=None,
            resolved_ip=resolved_ip,
            error=msg,
            timestamp=timestamp,
        )
    except OSError as exc:
        msg = f"TCP connection error for {host}:{port}: {exc}"
        logger.warning(msg)
        return TCPCheckResult(
            target=host,
            port=port,
            connected=False,
            connect_time_ms=None,
            resolved_ip=resolved_ip,
            error=msg,
            timestamp=timestamp,
        )
    finally:
        if sock is not None:
            try:
                sock.close()
            except OSError:
                pass
