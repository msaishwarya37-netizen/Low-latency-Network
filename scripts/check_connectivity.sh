#!/usr/bin/env bash
# =============================================================================
# check_connectivity.sh
# Quick connectivity, DNS, and TCP port check script with exit codes & logging.
#
# Usage:
#   ./scripts/check_connectivity.sh [HOST] [TCP_PORT]
# Examples:
#   ./scripts/check_connectivity.sh 127.0.0.1 9998
#   ./scripts/check_connectivity.sh google.com 443
# =============================================================================

set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
PROJECT_ROOT="$(cd "${SCRIPT_DIR}/.." && pwd)"
LOG_DIR="${PROJECT_ROOT}/logs"
CHECK_LOG="${LOG_DIR}/diagnostics.log"

TARGET_HOST="${1:-127.0.0.1}"
TARGET_PORT="${2:-9998}"

mkdir -p "${LOG_DIR}"

log() {
  local level="$1"
  shift
  local ts
  ts="$(date '+%Y-%m-%d %H:%M:%S')"
  echo "${ts} [${level}] target=${TARGET_HOST}:${TARGET_PORT} | $*" | tee -a "${CHECK_LOG}"
}

FAILURES=0

# 1. DNS check
if command -v getent >/dev/null 2>&1; then
  if getent hosts "${TARGET_HOST}" >/dev/null 2>&1; then
    log "INFO" "DNS resolution OK"
  else
    log "ERROR" "DNS resolution FAILED for ${TARGET_HOST}"
    FAILURES=$((FAILURES + 1))
  fi
fi

# 2. ICMP ping check (non-fatal if blocked)
if command -v ping >/dev/null 2>&1; then
  if ping -c 2 -W 2 "${TARGET_HOST}" >/dev/null 2>&1; then
    log "INFO" "ICMP ping reachable"
  else
    log "WARNING" "ICMP ping unreachable or filtered"
  fi
fi

# 3. TCP port connectivity check using bash /dev/tcp
if timeout 2 bash -c "</dev/tcp/${TARGET_HOST}/${TARGET_PORT}" 2>/dev/null; then
  log "INFO" "TCP port ${TARGET_PORT} is OPEN"
else
  log "ERROR" "TCP port ${TARGET_PORT} is CLOSED or timed out"
  FAILURES=$((FAILURES + 1))
fi

if [[ "${FAILURES}" -gt 0 ]]; then
  log "ERROR" "Connectivity check finished with ${FAILURES} failure(s)."
  exit 1
fi

log "INFO" "Connectivity check PASSED."
exit 0
