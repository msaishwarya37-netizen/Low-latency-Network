#!/usr/bin/env bash
# =============================================================================
# start_monitoring.sh
# Starts the Low-Latency Network Monitoring & Performance Analyzer backend
# in the background, verifies dependencies, and stores the PID safely.
# =============================================================================

set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
PROJECT_ROOT="$(cd "${SCRIPT_DIR}/.." && pwd)"
BACKEND_DIR="${PROJECT_ROOT}/backend"
LOG_DIR="${PROJECT_ROOT}/logs"
PID_FILE="${LOG_DIR}/monitor.pid"
OUT_LOG="${LOG_DIR}/backend_stdout.log"

mkdir -p "${LOG_DIR}"

log() {
  local ts
  ts="$(date '+%Y-%m-%d %H:%M:%S')"
  echo "${ts} [START] $*" | tee -a "${LOG_DIR}/automation.log"
}

# Check if already running
if [[ -f "${PID_FILE}" ]]; then
  EXISTING_PID="$(cat "${PID_FILE}")"
  if [[ -n "${EXISTING_PID}" ]] && kill -0 "${EXISTING_PID}" 2>/dev/null; then
    log "Monitoring backend is already running (PID=${EXISTING_PID})."
    exit 0
  else
    log "Removing stale PID file (${EXISTING_PID})."
    rm -f "${PID_FILE}"
  fi
fi

# Prefer project virtual environment if present
if [[ -x "${PROJECT_ROOT}/.venv/bin/python" ]]; then
  PYTHON_BIN="${PROJECT_ROOT}/.venv/bin/python"
elif [[ -x "${BACKEND_DIR}/.venv/bin/python" ]]; then
  PYTHON_BIN="${BACKEND_DIR}/.venv/bin/python"
elif command -v python3 >/dev/null 2>&1; then
  PYTHON_BIN="$(command -v python3)"
else
  log "ERROR: python3 is not installed. Run: sudo apt install python3 python3-venv python3-pip"
  exit 1
fi

# Verify required Python packages are installed
if ! "${PYTHON_BIN}" -c "import flask, prometheus_client" >/dev/null 2>&1; then
  log "ERROR: Missing Python dependencies (flask, prometheus_client)."
  log "Install them with: ${PYTHON_BIN} -m pip install -r ${BACKEND_DIR}/requirements.txt"
  exit 1
fi

# Load optional .env file for PORT display
PORT_VAL="8000"
if [[ -f "${PROJECT_ROOT}/.env" ]]; then
  ENV_PORT="$(grep -E '^PORT=' "${PROJECT_ROOT}/.env" | tail -n1 | cut -d'=' -f2 | tr -d '[:space:]' || true)"
  if [[ -n "${ENV_PORT}" ]]; then
    PORT_VAL="${ENV_PORT}"
  fi
fi

log "Starting backend using ${PYTHON_BIN} ..."
cd "${PROJECT_ROOT}"
nohup "${PYTHON_BIN}" "${BACKEND_DIR}/app.py" >> "${OUT_LOG}" 2>&1 < /dev/null &
APP_PID=$!
echo "${APP_PID}" > "${PID_FILE}"

# Wait briefly and verify process stayed alive
sleep 2
if kill -0 "${APP_PID}" 2>/dev/null; then
  log "SUCCESS: Monitoring backend running (PID=${APP_PID})."
  log "Web Dashboard:      http://localhost:${PORT_VAL}/"
  log "Prometheus Metrics: http://localhost:${PORT_VAL}/metrics"
  log "Health Check:       http://localhost:${PORT_VAL}/api/health"
  log "Stdout Log:         ${OUT_LOG}"
else
  log "ERROR: Backend failed to stay running. Last 20 lines of ${OUT_LOG}:"
  tail -n 20 "${OUT_LOG}" || true
  rm -f "${PID_FILE}"
  exit 1
fi
