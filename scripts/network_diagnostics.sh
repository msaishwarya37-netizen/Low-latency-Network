#!/usr/bin/env bash
# =============================================================================
# network_diagnostics.sh
# Runs comprehensive Ubuntu/WSL Linux network diagnostics and writes a
# timestamped report to logs/diagnostics_bash.log.
#
# Usage:
#   ./scripts/network_diagnostics.sh [TARGET_HOST] [DNS_HOST]
# Example:
#   ./scripts/network_diagnostics.sh 127.0.0.1 google.com
# =============================================================================

set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
PROJECT_ROOT="$(cd "${SCRIPT_DIR}/.." && pwd)"
LOG_DIR="${PROJECT_ROOT}/logs"
DIAG_LOG="${LOG_DIR}/diagnostics_bash.log"

TARGET_HOST="${1:-127.0.0.1}"
DNS_HOST="${2:-localhost}"
PORTS_TO_CHECK=(22 53 80 443 8000 9090 3000 9998 9999)

mkdir -p "${LOG_DIR}"

section() {
  echo ""
  echo "================================================================="
  echo " $1"
  echo "================================================================="
}

run_report() {
  echo "Network Diagnostics Report - $(date '+%Y-%m-%d %H:%M:%S %Z')"
  echo "Host: $(hostname) | OS: $(uname -srm)"
  echo "Target Host: ${TARGET_HOST} | DNS Check Host: ${DNS_HOST}"

  section "1. NETWORK INTERFACES"
  if command -v ip >/dev/null 2>&1; then
    ip -brief addr || true
  elif command -v ifconfig >/dev/null 2>&1; then
    ifconfig || true
  else
    echo "Neither 'ip' nor 'ifconfig' command found."
  fi

  section "2. ROUTING TABLE"
  if command -v ip >/dev/null 2>&1; then
    ip route || true
  elif command -v route >/dev/null 2>&1; then
    route -n || true
  else
    echo "Routing command unavailable."
  fi

  section "3. DNS RESOLUTION CHECK (${DNS_HOST})"
  if command -v getent >/dev/null 2>&1; then
    if getent hosts "${DNS_HOST}"; then
      echo "DNS status: OK"
    else
      echo "DNS status: FAILED for ${DNS_HOST}"
    fi
  elif command -v dig >/dev/null 2>&1; then
    dig +short "${DNS_HOST}" || echo "DNS status: FAILED"
  elif command -v nslookup >/dev/null 2>&1; then
    nslookup "${DNS_HOST}" || echo "DNS status: FAILED"
  else
    echo "No DNS lookup utility (getent/dig/nslookup) found."
  fi

  section "4. ICMP REACHABILITY PING (${TARGET_HOST})"
  if command -v ping >/dev/null 2>&1; then
    if ping -c 4 -W 2 "${TARGET_HOST}"; then
      echo "Ping status: REACHABLE"
    else
      echo "Ping status: UNREACHABLE or ICMP blocked"
    fi
  else
    echo "'ping' utility not installed (install with: sudo apt install iputils-ping)."
  fi

  section "5. TCP PORT AVAILABILITY (${TARGET_HOST})"
  for port in "${PORTS_TO_CHECK[@]}"; do
    if timeout 1 bash -c "</dev/tcp/${TARGET_HOST}/${port}" 2>/dev/null; then
      echo "  [OPEN]   ${TARGET_HOST}:${port}"
    else
      echo "  [CLOSED] ${TARGET_HOST}:${port}"
    fi
  done

  section "6. LOCAL LISTENING SOCKETS"
  if command -v ss >/dev/null 2>&1; then
    ss -tulnp 2>/dev/null | head -n 25 || ss -tuln | head -n 25 || true
  elif command -v netstat >/dev/null 2>&1; then
    netstat -tuln | head -n 25 || true
  else
    echo "Neither 'ss' nor 'netstat' command found."
  fi

  section "7. MONITORING SERVICE ENDPOINTS"
  if command -v curl >/dev/null 2>&1; then
    echo -n "Backend /api/health: "
    curl -s --max-time 2 http://127.0.0.1:8000/api/health || echo "UNREACHABLE"
    echo ""
    echo -n "Prometheus :9090/-/healthy: "
    curl -s --max-time 2 http://127.0.0.1:9090/-/healthy || echo "UNREACHABLE"
    echo ""
    echo -n "Grafana :3000/api/health: "
    curl -s --max-time 2 http://127.0.0.1:3000/api/health || echo "UNREACHABLE"
    echo ""
  else
    echo "'curl' not installed."
  fi

  echo ""
  echo "Report saved to: ${DIAG_LOG}"
}

run_report 2>&1 | tee -a "${DIAG_LOG}"
