"""Controlled TCP throughput measurement module and sink server.

Transfers a configurable payload over a real TCP socket connection to a
controlled ``TCPThroughputServer`` (or any server supporting the simple length
prefixed protocol), measures exact transfer duration with ``time.perf_counter()``,
and computes throughput in KB/s, MB/s, and Mbps.
"""

from __future__ import annotations

import json
import logging
import socket
import struct
import threading
import time
from dataclasses import dataclass, asdict
from typing import Any, Dict, Optional

logger = logging.getLogger(__name__)

_HEADER_STRUCT = struct.Struct("!Q")  # 8-byte unsigned big-endian byte count
_CHUNK_SIZE = 65536  # 64 KB chunks


@dataclass
class ThroughputResult:
    """Result of a controlled TCP throughput transfer test."""

    target: str
    port: int
    success: bool
    bytes_transferred: int
    duration_seconds: float
    throughput_kbps: float
    throughput_mbs: float
    throughput_mbps: float
    error: Optional[str]
    timestamp: float

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)


def calculate_throughput(bytes_transferred: int, duration_seconds: float) -> Dict[str, float]:
    """Compute KB/s (decimal 1000-byte or binary 1024-byte), MB/s, and Mbps.

    Uses standard networking conventions:
    - KB/s = bytes / 1024 / seconds
    - MB/s = bytes / (1024 * 1024) / seconds
    - Mbps = (bytes * 8) / 1_000_000 / seconds
    """
    if bytes_transferred <= 0 or duration_seconds <= 0:
        return {"kbps": 0.0, "mbs": 0.0, "mbps": 0.0}

    kbps = (bytes_transferred / 1024.0) / duration_seconds
    mbs = (bytes_transferred / (1024.0 * 1024.0)) / duration_seconds
    mbps = (bytes_transferred * 8.0) / 1_000_000.0 / duration_seconds
    return {
        "kbps": round(kbps, 3),
        "mbs": round(mbs, 4),
        "mbps": round(mbps, 4),
    }


def _recv_exact(conn: socket.socket, n_bytes: int) -> bytes:
    """Read exactly ``n_bytes`` from a TCP stream or return fewer on EOF."""
    chunks = bytearray()
    while len(chunks) < n_bytes:
        chunk = conn.recv(n_bytes - len(chunks))
        if not chunk:
            break
        chunks.extend(chunk)
    return bytes(chunks)


class TCPThroughputServer:
    """Controlled TCP sink server for both handshake tests and throughput tests.

    Protocol:
    - If a client connects and closes immediately (TCP handshake probe), the
      server simply closes cleanly without logging an error.
    - If a client sends an 8-byte big-endian ``total_bytes`` header, the server
      receives exactly that many bytes and replies with a JSON acknowledgment.
    """

    def __init__(self, bind_host: str = "127.0.0.1", bind_port: int = 9998) -> None:
        self.bind_host = bind_host
        self.bind_port = bind_port
        self._sock: Optional[socket.socket] = None
        self._thread: Optional[threading.Thread] = None
        self._stop_event = threading.Event()
        self.total_bytes_received = 0
        self.connections_handled = 0

    @property
    def is_running(self) -> bool:
        return self._thread is not None and self._thread.is_alive()

    def start(self) -> int:
        """Bind listening TCP socket and start accept loop in a daemon thread."""
        if self.is_running:
            return self.bind_port

        self._stop_event.clear()
        sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        sock.bind((self.bind_host, self.bind_port))
        sock.listen(64)
        sock.settimeout(0.5)
        self._sock = sock
        # Capture ephemeral port when caller binds to port 0 (useful in tests).
        self.bind_port = sock.getsockname()[1]

        self._thread = threading.Thread(
            target=self._accept_loop,
            name="tcp-throughput-server",
            daemon=True,
        )
        self._thread.start()
        logger.info("TCP throughput server listening on %s:%d", self.bind_host, self.bind_port)
        return self.bind_port

    def _accept_loop(self) -> None:
        sock = self._sock
        if sock is None:
            return
        while not self._stop_event.is_set():
            try:
                conn, addr = sock.accept()
            except socket.timeout:
                continue
            except OSError as exc:
                if not self._stop_event.is_set():
                    logger.warning("TCP throughput server accept error: %s", exc)
                break
            worker = threading.Thread(
                target=self._handle_client,
                args=(conn, addr),
                daemon=True,
            )
            worker.start()

    def _handle_client(self, conn: socket.socket, addr: Any) -> None:
        self.connections_handled += 1
        try:
            conn.settimeout(5.0)
            header = _recv_exact(conn, _HEADER_STRUCT.size)
            if len(header) < _HEADER_STRUCT.size:
                # Normal TCP handshake probe that closed without sending payload.
                return

            (expected_bytes,) = _HEADER_STRUCT.unpack(header)
            # Guard against accidental huge allocations / malformed clients (cap 100 MB).
            max_allowed = 100 * 1024 * 1024
            if expected_bytes > max_allowed:
                ack = json.dumps({"ok": False, "error": "payload exceeds limit"}).encode("utf-8")
                conn.sendall(ack)
                return

            received = 0
            while received < expected_bytes:
                to_read = min(_CHUNK_SIZE, expected_bytes - received)
                chunk = conn.recv(to_read)
                if not chunk:
                    break
                received += len(chunk)

            self.total_bytes_received += received
            ack = json.dumps({"ok": True, "bytes_received": received}).encode("utf-8")
            conn.sendall(ack)
        except (socket.timeout, ConnectionResetError, BrokenPipeError):
            logger.debug("TCP throughput client %s disconnected early.", addr)
        except OSError as exc:
            logger.debug("TCP throughput client %s error: %s", addr, exc)
        finally:
            try:
                conn.close()
            except OSError:
                pass

    def stop(self) -> None:
        """Stop the accept loop and close the listening socket."""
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
        logger.info("TCP throughput server stopped.")


def measure_tcp_throughput(
    host: str,
    port: int,
    total_bytes: int = 524288,
    timeout: float = 5.0,
) -> ThroughputResult:
    """Measure TCP upload throughput by transferring ``total_bytes`` to ``host:port``."""
    timestamp = time.time()
    host = (host or "").strip()
    total_bytes = max(1024, int(total_bytes))

    if not host:
        return ThroughputResult(
            target=host,
            port=port,
            success=False,
            bytes_transferred=0,
            duration_seconds=0.0,
            throughput_kbps=0.0,
            throughput_mbs=0.0,
            throughput_mbps=0.0,
            error="Throughput target host is empty.",
            timestamp=timestamp,
        )

    sock: Optional[socket.socket] = None
    bytes_sent = 0

    try:
        addr_info = socket.getaddrinfo(host, port, type=socket.SOCK_STREAM)
        family, socktype, proto, _, sockaddr = addr_info[0]
        sock = socket.socket(family, socktype, proto)
        sock.settimeout(max(0.5, float(timeout)))
        sock.connect(sockaddr)

        # Deterministic non-zero byte pattern for safe controlled testing.
        payload_chunk = b"N" * _CHUNK_SIZE
        header = _HEADER_STRUCT.pack(total_bytes)

        start = time.perf_counter()
        sock.sendall(header)

        remaining = total_bytes
        while remaining > 0:
            chunk = payload_chunk if remaining >= _CHUNK_SIZE else payload_chunk[:remaining]
            sock.sendall(chunk)
            bytes_sent += len(chunk)
            remaining -= len(chunk)

        # Wait for server ACK so we measure end-to-end receipt, not just socket buffer fill.
        ack_raw = sock.recv(1024)
        duration = max(time.perf_counter() - start, 1e-6)

        verified_bytes = bytes_sent
        if ack_raw:
            try:
                ack = json.loads(ack_raw.decode("utf-8"))
                if not ack.get("ok", True):
                    return ThroughputResult(
                        target=host,
                        port=port,
                        success=False,
                        bytes_transferred=0,
                        duration_seconds=round(duration, 6),
                        throughput_kbps=0.0,
                        throughput_mbs=0.0,
                        throughput_mbps=0.0,
                        error=ack.get("error", "Throughput server rejected payload."),
                        timestamp=timestamp,
                    )
                verified_bytes = int(ack.get("bytes_received", bytes_sent))
            except (UnicodeDecodeError, json.JSONDecodeError, ValueError):
                # Fallback if server echoed raw bytes without JSON.
                verified_bytes = bytes_sent

        rates = calculate_throughput(verified_bytes, duration)
        return ThroughputResult(
            target=host,
            port=port,
            success=True,
            bytes_transferred=verified_bytes,
            duration_seconds=round(duration, 6),
            throughput_kbps=rates["kbps"],
            throughput_mbs=rates["mbs"],
            throughput_mbps=rates["mbps"],
            error=None,
            timestamp=timestamp,
        )
    except socket.gaierror as exc:
        msg = f"DNS resolution failed for throughput target {host}: {exc}"
        logger.warning(msg)
    except socket.timeout:
        msg = f"Throughput test timed out after {timeout:.1f}s ({host}:{port})"
        logger.warning(msg)
    except ConnectionRefusedError:
        msg = f"Throughput server refused connection at {host}:{port}"
        logger.warning(msg)
    except OSError as exc:
        msg = f"Throughput transfer error for {host}:{port}: {exc}"
        logger.warning(msg)
    finally:
        if sock is not None:
            try:
                sock.close()
            except OSError:
                pass

    return ThroughputResult(
        target=host,
        port=port,
        success=False,
        bytes_transferred=bytes_sent,
        duration_seconds=0.0,
        throughput_kbps=0.0,
        throughput_mbs=0.0,
        throughput_mbps=0.0,
        error=msg,
        timestamp=timestamp,
    )
