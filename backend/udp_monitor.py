"""UDP connectivity monitoring and controlled UDP Echo Server.

Because UDP is connectionless, reliable monitoring requires sending numbered
probe datagrams to a controlled echo server and verifying which sequence
numbers are echoed back within the timeout window.
"""

from __future__ import annotations

import json
import logging
import socket
import threading
import time
from dataclasses import dataclass, asdict
from typing import Any, Dict, List, Optional

logger = logging.getLogger(__name__)


@dataclass
class UDPProbeResult:
    """Aggregated result of a sequence-numbered UDP probe batch."""

    target: str
    port: int
    connected: bool
    packets_sent: int
    packets_received: int
    packets_lost: int
    missing_sequences: List[int]
    packet_loss_percent: float
    avg_rtt_ms: Optional[float]
    min_rtt_ms: Optional[float]
    max_rtt_ms: Optional[float]
    error: Optional[str]
    timestamp: float

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)


class UDPEchoServer:
    """Lightweight threaded UDP echo server used for controlled UDP testing.

    Listens on a configurable host and port, logs packet receipts at DEBUG level,
    and echoes received probe datagrams directly back to the sender.
    """

    def __init__(self, bind_host: str = "127.0.0.1", bind_port: int = 9999) -> None:
        self.bind_host = bind_host
        self.bind_port = bind_port
        self._sock: Optional[socket.socket] = None
        self._thread: Optional[threading.Thread] = None
        self._stop_event = threading.Event()
        self.packets_echoed = 0

    @property
    def is_running(self) -> bool:
        return self._thread is not None and self._thread.is_alive()

    def start(self) -> int:
        """Bind socket and start echo loop in a daemon thread. Returns bound port."""
        if self.is_running:
            return self.bind_port

        self._stop_event.clear()
        sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        sock.bind((self.bind_host, self.bind_port))
        sock.settimeout(0.5)
        self._sock = sock
        # Capture ephemeral port when caller binds to port 0 (useful in unit tests).
        self.bind_port = sock.getsockname()[1]

        self._thread = threading.Thread(
            target=self._serve,
            name="udp-echo-server",
            daemon=True,
        )
        self._thread.start()
        logger.info("UDP echo server listening on %s:%d", self.bind_host, self.bind_port)
        return self.bind_port

    def _serve(self) -> None:
        sock = self._sock
        if sock is None:
            return
        while not self._stop_event.is_set():
            try:
                data, addr = sock.recvfrom(4096)
            except socket.timeout:
                continue
            except OSError as exc:
                if not self._stop_event.is_set():
                    logger.warning("UDP echo server receive error: %s", exc)
                break
            try:
                sock.sendto(data, addr)
                self.packets_echoed += 1
            except OSError as exc:
                logger.warning("UDP echo server send error to %s: %s", addr, exc)

    def stop(self) -> None:
        """Signal the echo loop to terminate and close its UDP socket."""
        self._stop_event.set()
        if self._thread is not None:
            self._thread.join(timeout=2.0)
            self._thread = None
        if self._sock is not None:
            try:
                self._sock.close()
            except OSError:
                pass
            self._sock = None
        logger.info("UDP echo server stopped.")


def probe_udp(
    host: str,
    port: int,
    count: int = 10,
    timeout: float = 1.0,
) -> UDPProbeResult:
    """Send sequence-numbered UDP probes and measure responses and packet loss.

    Each datagram carries a small JSON payload:
    ``{"seq": <int>, "run_id": <int>, "ts": <monotonic_ns>}``.
    Only matching ``run_id`` + ``seq`` replies are counted as valid responses.
    """
    timestamp = time.time()
    count = max(1, int(count))
    host = (host or "").strip()

    if not host:
        return UDPProbeResult(
            target=host,
            port=port,
            connected=False,
            packets_sent=0,
            packets_received=0,
            packets_lost=0,
            missing_sequences=[],
            packet_loss_percent=100.0,
            avg_rtt_ms=None,
            min_rtt_ms=None,
            max_rtt_ms=None,
            error="UDP target host is empty.",
            timestamp=timestamp,
        )

    sock: Optional[socket.socket] = None
    received_rtts: List[float] = []
    missing_sequences: List[int] = []
    last_error: Optional[str] = None
    run_id = time.time_ns() & 0xFFFFFFFF

    try:
        addr_info = socket.getaddrinfo(host, port, type=socket.SOCK_DGRAM)
        family, socktype, proto, _, sockaddr = addr_info[0]
        sock = socket.socket(family, socktype, proto)
        sock.settimeout(max(0.1, float(timeout)))

        for seq in range(1, count + 1):
            payload = json.dumps(
                {"seq": seq, "run_id": run_id, "ts": time.perf_counter_ns()}
            ).encode("utf-8")

            try:
                send_time = time.perf_counter()
                sock.sendto(payload, sockaddr)

                # Wait for the matching reply within the per-probe deadline.
                deadline = send_time + max(0.1, float(timeout))
                matched = False
                while time.perf_counter() < deadline:
                    remaining = max(0.01, deadline - time.perf_counter())
                    sock.settimeout(remaining)
                    reply_bytes, _ = sock.recvfrom(4096)
                    recv_time = time.perf_counter()
                    try:
                        reply = json.loads(reply_bytes.decode("utf-8"))
                    except (UnicodeDecodeError, json.JSONDecodeError):
                        continue
                    if reply.get("run_id") == run_id and reply.get("seq") == seq:
                        received_rtts.append((recv_time - send_time) * 1000.0)
                        matched = True
                        break

                if not matched:
                    missing_sequences.append(seq)
            except socket.timeout:
                missing_sequences.append(seq)
                last_error = f"UDP probe timeout for seq={seq} ({host}:{port})"
            except ConnectionResetError:
                # On Windows/Linux connected UDP, ICMP Port Unreachable maps here.
                missing_sequences.append(seq)
                last_error = f"UDP port unreachable on {host}:{port}"
            except OSError as exc:
                missing_sequences.append(seq)
                last_error = f"UDP socket error for {host}:{port}: {exc}"

    except socket.gaierror as exc:
        last_error = f"DNS resolution failed for {host}: {exc}"
        missing_sequences = list(range(1, count + 1))
    except OSError as exc:
        last_error = f"Failed to initialize UDP socket for {host}:{port}: {exc}"
        missing_sequences = list(range(1, count + 1))
    finally:
        if sock is not None:
            try:
                sock.close()
            except OSError:
                pass

    received = len(received_rtts)
    lost = count - received
    loss_percent = round((lost / count) * 100.0, 2)
    connected = received > 0

    avg_rtt = round(sum(received_rtts) / received, 3) if received else None
    min_rtt = round(min(received_rtts), 3) if received else None
    max_rtt = round(max(received_rtts), 3) if received else None

    if connected and lost == 0:
        last_error = None
    elif not connected and last_error is None:
        last_error = f"All {count} UDP probes lost to {host}:{port}"

    return UDPProbeResult(
        target=host,
        port=port,
        connected=connected,
        packets_sent=count,
        packets_received=received,
        packets_lost=lost,
        missing_sequences=missing_sequences,
        packet_loss_percent=loss_percent,
        avg_rtt_ms=avg_rtt,
        min_rtt_ms=min_rtt,
        max_rtt_ms=max_rtt,
        error=last_error,
        timestamp=timestamp,
    )
