"""Flask web server, REST API, and Prometheus exporter entrypoint.

Serves:
- ``/``                       -> Dark-themed Network Operations Dashboard (HTML/CSS/JS)
- ``/metrics``                -> Prometheus scrape endpoint (text/plain exposition format)
- ``/api/health``             -> Liveness check
- ``/api/status``             -> Monitoring service state & active config
- ``/api/metrics``            -> Live metrics snapshot, history series, & diagnostics
- ``/api/monitoring/start``   -> Start background monitoring thread
- ``/api/monitoring/stop``    -> Stop background monitoring thread
- ``/api/monitoring/refresh`` -> Trigger an immediate probe cycle
- ``/api/diagnostics/run``    -> Run automated DNS/port/interface diagnostics
- ``/api/config``             -> View or update runtime configuration
- ``/api/logs``               -> Recent diagnostic & monitoring logs
"""

from __future__ import annotations

import atexit
import logging
import signal
import sys
from pathlib import Path
from typing import Optional

from flask import Flask, Response, jsonify, request, send_from_directory
from prometheus_client import CONTENT_TYPE_LATEST, generate_latest

# Ensure sibling modules resolve whether launched from root or backend/.
BACKEND_DIR = Path(__file__).resolve().parent
PROJECT_ROOT = BACKEND_DIR.parent
FRONTEND_DIR = PROJECT_ROOT / "frontend"

if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from config import MonitorConfig
from network_monitor import NetworkMonitor

logger = logging.getLogger(__name__)


def create_app(
    config: Optional[MonitorConfig] = None,
    auto_start: Optional[bool] = None,
) -> Flask:
    """Application factory creating a configured Flask instance and monitor."""
    cfg = config or MonitorConfig.from_env()
    monitor = NetworkMonitor(cfg)

    app = Flask(
        __name__,
        static_folder=str(FRONTEND_DIR),
        static_url_path="",
    )
    app.config["MONITOR"] = monitor

    should_start = cfg.auto_start_monitoring if auto_start is None else auto_start
    if should_start:
        monitor.start()

    # ------------------------------------------------------------------
    # Frontend Dashboard Routes
    # ------------------------------------------------------------------
    @app.get("/")
    def index():
        return send_from_directory(FRONTEND_DIR, "index.html")

    # ------------------------------------------------------------------
    # Prometheus Scrape Endpoint
    # ------------------------------------------------------------------
    @app.get("/metrics")
    def prometheus_metrics() -> Response:
        payload = generate_latest()
        return Response(payload, status=200, mimetype=CONTENT_TYPE_LATEST)

    # ------------------------------------------------------------------
    # REST API Endpoints
    # ------------------------------------------------------------------
    @app.get("/api/health")
    def health():
        return jsonify(
            {
                "status": "ok",
                "monitoring_running": monitor.is_running,
                "target_host": monitor.config.target_host,
            }
        )

    @app.get("/api/status")
    def status():
        return jsonify(monitor.get_status())

    @app.get("/api/metrics")
    def api_metrics():
        return jsonify(monitor.get_metrics_payload())

    @app.post("/api/monitoring/start")
    def start_monitoring():
        started = monitor.start()
        return jsonify(
            {
                "ok": True,
                "started": started,
                "running": monitor.is_running,
                "message": "Monitoring started." if started else "Monitoring is already running.",
            }
        )

    @app.post("/api/monitoring/stop")
    def stop_monitoring():
        stopped = monitor.stop()
        return jsonify(
            {
                "ok": True,
                "stopped": stopped,
                "running": monitor.is_running,
                "message": "Monitoring stopped." if stopped else "Monitoring was not running.",
            }
        )

    @app.post("/api/monitoring/refresh")
    def refresh_metrics():
        try:
            snapshot = monitor.trigger_refresh()
            return jsonify(
                {
                    "ok": True,
                    "message": "Metrics refreshed.",
                    "latest": snapshot,
                    "data": monitor.get_metrics_payload(),
                }
            )
        except Exception as exc:  # noqa: BLE001
            logger.exception("Manual refresh failed: %s", exc)
            return jsonify({"ok": False, "message": str(exc)}), 500

    @app.post("/api/diagnostics/run")
    def run_diagnostics_endpoint():
        try:
            report = monitor.execute_diagnostics()
            return jsonify({"ok": True, "report": report})
        except Exception as exc:  # noqa: BLE001
            logger.exception("Diagnostics execution failed: %s", exc)
            return jsonify({"ok": False, "message": str(exc)}), 500

    @app.get("/api/config")
    def get_config():
        return jsonify({"ok": True, "config": monitor.config.to_public_dict()})

    @app.post("/api/config")
    def update_config():
        body = request.get_json(silent=True)
        if body is None:
            return jsonify({"ok": False, "message": "Invalid or missing JSON body."}), 400
        result = monitor.update_config(body)
        status_code = 200 if result["ok"] else 400
        return jsonify(result), status_code

    @app.get("/api/logs")
    def get_logs():
        raw_limit = request.args.get("limit", "80")
        level = request.args.get("level", "ALL")
        try:
            limit = int(raw_limit)
        except ValueError:
            limit = 80
        logs = monitor.get_recent_logs(limit=limit, level=level)
        return jsonify({"ok": True, "count": len(logs), "logs": logs})

    # Clean JSON error handlers
    @app.errorhandler(404)
    def handle_404(_err):
        if request.path.startswith("/api/"):
            return jsonify({"ok": False, "message": "API endpoint not found."}), 404
        return send_from_directory(FRONTEND_DIR, "index.html"), 200

    @app.errorhandler(500)
    def handle_500(err):
        logger.error("Unhandled server error: %s", err)
        return jsonify({"ok": False, "message": "Internal server error."}), 500

    return app


def main() -> None:
    cfg = MonitorConfig.from_env()
    app = create_app(config=cfg)
    monitor: NetworkMonitor = app.config["MONITOR"]

    def _cleanup(*_args) -> None:
        monitor.shutdown()

    atexit.register(_cleanup)
    signal.signal(signal.SIGTERM, lambda s, f: (_cleanup(), sys.exit(0)))

    logger.info(
        "Starting Network Monitoring Dashboard at http://%s:%d (Prometheus: /metrics)",
        cfg.host,
        cfg.port,
    )
    # threaded=True lets Prometheus scrape while API refreshes run concurrently.
    app.run(
        host=cfg.host,
        port=cfg.port,
        debug=cfg.debug,
        threaded=True,
        use_reloader=False,
    )


if __name__ == "__main__":
    main()
