"""Automated network diagnostics module.

Performs real connectivity checks, DNS resolution tests, TCP port scans across
selected service ports, local network interface inspection, and persists
structured diagnostic reports to ``logs/diagnostics.log``.
"""

from __future__ import annotations

import json
import logging
import platform
import socket
import subprocess
import time
from dataclasses import dataclass, asdict
from pathlib import Path
from typing import Any, Dict, List, Optional

from tcp_monitor import check_tcp_connection

logger = logging.getLogger(__name__)


@dataclass
class DNSCheckResult:
    """Outcome of a DNS lookup test."""

    hostname: str
    resolved: bool
    ip_addresses: List[str]
    resolution_time_ms: Optional[float]
    error: Optional[str]

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)


def check_dns_resolution(hostname: str) -> DNSCheckResult:
    """Resolve ``hostname`` via system DNS and measure lookup time in ms."""
    hostname = (hostname or "").strip()
    if not hostname:
        return DNSCheckResult(
            hostname=hostname,
            resolved=False,
            ip_addresses=[],
            resolution_time_ms=None,
            error="Hostname is empty.",
        )

    start = time.perf_counter()
    try:
        infos = socket.getaddrinfo(hostname, None)
        elapsed_ms = (time.perf_counter() - start) * 1000.0
        ips = sorted({info[4][0] for info in infos})
        return DNSCheckResult(
            hostname=hostname,
            resolved=True,
            ip_addresses=ips,
            resolution_time_ms=round(elapsed_ms, 3),
            error=None,
        )
    except socket.gaierror as exc:
        return DNSCheckResult(
            hostname=hostname,
            resolved=False,
            ip_addresses=[],
            resolution_time_ms=None,
            error=f"DNS resolution failed: {exc}",
        )
    except OSError as exc:
        return DNSCheckResult(
            hostname=hostname,
            resolved=False,
            ip_addresses=[],
            resolution_time_ms=None,
            error=f"DNS socket error: {exc}",
        )


def check_tcp_ports(
    host: str,
    ports: List[int],
    timeout: float = 1.0,
) -> List[Dict[str, Any]]:
    """Probe each port in ``ports`` and report availability and handshake time."""
    results: List[Dict[str, Any]] = []
    for port in ports:
        res = check_tcp_connection(host, int(port), timeout=timeout)
        results.append(
            {
                "port": int(port),
                "open": res.connected,
                "connect_time_ms": res.connect_time_ms,
                "error": res.error,
            }
        )
    return results


def get_network_interfaces() -> Dict[str, Any]:
    """Gather basic host and network interface details safely across Linux/WSL/Windows."""
    hostname = socket.gethostname()
    local_ips: List[str] = []
    try:
        for info in socket.getaddrinfo(hostname, None):
            ip = info[4][0]
            if ip not in local_ips:
                local_ips.append(ip)
    except OSError:
        pass

    raw_output = ""
    source = "socket"
    system = platform.system().lower()
    commands = (
        [["ip", "-brief", "addr"], ["ifconfig"]]
        if system != "windows"
        else [["ipconfig"]]
    )
    for cmd in commands:
        try:
            proc = subprocess.run(
                cmd,
                capture_output=True,
                text=True,
                timeout=3.0,
                check=False,
            )
            if proc.returncode == 0 and proc.stdout.strip():
                raw_output = proc.stdout.strip()
                source = " ".join(cmd)
                break
        except (FileNotFoundError, subprocess.TimeoutExpired, OSError):
            continue

    return {
        "hostname": hostname,
        "platform": f"{platform.system()} {platform.release()}",
        "local_ips": local_ips,
        "command": source,
        "summary": raw_output[:2000] if raw_output else "No interface command output available.",
    }


def record_diagnostic_log(log_dir: str, report: Dict[str, Any]) -> None:
    """Append a structured diagnostic summary line to ``diagnostics.log``."""
    try:
        path = Path(log_dir)
        path.mkdir(parents=True, exist_ok=True)
        diag_file = path / "diagnostics.log"
        timestamp_iso = time.strftime("%Y-%m-%d %H:%M:%S", time.localtime())
        status = report.get("overall_status", "UNKNOWN")
        target = report.get("target_host", "n/a")
        issues = report.get("issues", [])
        issue_text = "; ".join(issues) if issues else "All diagnostic checks passed."
        line = f"{timestamp_iso} [{status}] target={target} | {issue_text}\n"
        with diag_file.open("a", encoding="utf-8") as fh:
            fh.write(line)

        # Also update latest JSON snapshot for inspection tools.
        snapshot_file = path / "last_diagnostics.json"
        snapshot_file.write_text(json.dumps(report, indent=2), encoding="utf-8")
    except OSError as exc:
        logger.warning("Failed to write diagnostic log: %s", exc)


def run_diagnostics(
    target_host: str,
    dns_check_host: str,
    ports: List[int],
    timeout: float = 1.5,
    log_dir: Optional[str] = None,
) -> Dict[str, Any]:
    """Execute full automated diagnostic suite and return a structured report."""
    timestamp = time.time()
    issues: List[str] = []

    dns_result = check_dns_resolution(dns_check_host)
    if not dns_result.resolved:
        issues.append(f"DNS lookup failed for {dns_check_host}: {dns_result.error}")

    target_dns = check_dns_resolution(target_host)
    reachable = target_dns.resolved
    if not target_dns.resolved:
        issues.append(f"Target host {target_host} could not be resolved: {target_dns.error}")

    port_results = check_tcp_ports(target_host, ports, timeout=timeout) if reachable else [
        {
            "port": int(p),
            "open": False,
            "connect_time_ms": None,
            "error": "Skipped because target host is unreachable.",
        }
        for p in ports
    ]
    open_ports = [p["port"] for p in port_results if p["open"]]
    if reachable and not open_ports:
        issues.append(f"No monitored TCP ports open on {target_host} ({ports}).")

    interfaces = get_network_interfaces()
    overall_status = "HEALTHY" if not issues else ("DEGRADED" if reachable else "CRITICAL")

    report: Dict[str, Any] = {
        "timestamp": timestamp,
        "timestamp_iso": time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(timestamp)),
        "target_host": target_host,
        "reachable": reachable,
        "overall_status": overall_status,
        "dns_check": dns_result.to_dict(),
        "target_dns": target_dns.to_dict(),
        "ports": port_results,
        "open_ports": open_ports,
        "interfaces": interfaces,
        "issues": issues,
    }

    if log_dir:
        record_diagnostic_log(log_dir, report)

    return report
