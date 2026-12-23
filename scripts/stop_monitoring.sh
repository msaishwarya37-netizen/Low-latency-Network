#!/usr/bin/env bash
# =============================================================================
# stop_monitoring.sh
# Gracefully stops the Network Monitoring backend using its recorded PID file.
# =============================================================================

set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
PROJECT_ROOT="$(cd "${SCRIPT_DIR}/.." && pwd)"
LOG_DIR="${PROJECT_ROOT}/logs"
PID_FILE="${LOG_DIR}/monitor.pid"

mkdir -p "${LOG_DIR}"

log() {
  local ts
  ts="$(date '+%Y-%m-%d %H:%M:%S')"
  echo "${ts} [STOP] $*" | tee -a "${LOG_DIR}/automation.log"
}

if [[ ! -f "${PID_FILE}" ]]; then
  log "No PID file found at ${PID_FILE}. Checking for stray app.py processes..."
  if pgrep -f "backend/app.py" >/dev/null 2>&1; then
    pkill -TERM -f "backend/app.py" || true
    log "Sent SIGTERM to matching backend/app.py process(es)."
  else
    log "Monitoring backend is not running."
  fi
  exit 0
fi

PID="$(cat "${PID_FILE}")"
if [[ -z "${PID}" ]]; then
  rm -f "${PID_FILE}"
  log "PID file was empty; cleaned up."
  exit 0
fi

if ! kill -0 "${PID}" 2>/dev/null; then
  rm -f "${PID_FILE}"
  log "Process PID=${PID} is already stopped; removed stale PID file."
  exit 0
fi

log "Stopping monitoring backend (PID=${PID})..."
kill -TERM "${PID}" 2>/dev/null || true

# Wait up to 8 seconds for graceful shutdown
for _ in $(seq 1 16); do
  if ! kill -0 "${PID}" 2>/dev/null; then
    rm -f "${PID_FILE}"
    log "SUCCESS: Monitoring backend stopped cleanly."
    exit 0
  fi
  sleep 0.5
done

# Force terminate if still unresponsive
log "Process did not exit after SIGTERM; sending SIGKILL to PID=${PID}..."
kill -KILL "${PID}" 2>/dev/null || true
rm -f "${PID_FILE}"
log "Monitoring backend terminated."
