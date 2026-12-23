/**
 * Low-Latency Network Monitoring & Performance Analyzer — Dashboard Client
 *
 * Fetches live telemetry directly from the Flask backend API (no fake data),
 * renders interactive SVG time-series charts, controls monitoring state, and
 * displays automated diagnostics and rotating logs.
 */

(function () {
  "use strict";

  const POLL_INTERVAL_MS = 3000;
  let pollTimer = null;
  let configLoadedIntoForm = false;

  // ---------- Small DOM helpers ----------
  const el = (id) => document.getElementById(id);

  function setText(id, value) {
    const node = el(id);
    if (node) node.textContent = value;
  }

  function setBadge(id, text, tone) {
    const node = el(id);
    if (!node) return;
    node.textContent = text;
    node.className = "badge" + (tone ? " " + tone : "");
  }

  function fmtNum(val, decimals = 2, fallback = "—") {
    if (val === null || val === undefined || Number.isNaN(Number(val))) {
      return fallback;
    }
    return Number(val).toFixed(decimals);
  }

  function fmtBytes(bytes) {
    if (bytes === null || bytes === undefined || bytes <= 0) return "0 B";
    if (bytes >= 1024 * 1024) return (bytes / (1024 * 1024)).toFixed(2) + " MB";
    if (bytes >= 1024) return (bytes / 1024).toFixed(1) + " KB";
    return bytes + " B";
  }

  function escapeHtml(str) {
    return String(str)
      .replace(/&/g, "&amp;")
      .replace(/</g, "&lt;")
      .replace(/>/g, "&gt;")
      .replace(/"/g, "&quot;");
  }

  let toastTimeout = null;
  function showToast(message, isError = false) {
    const banner = el("toast-banner");
    if (!banner) return;
    banner.textContent = message;
    banner.className = "toast" + (isError ? " error" : "");
    clearTimeout(toastTimeout);
    toastTimeout = setTimeout(() => banner.classList.add("hidden"), 4500);
  }

  async function apiRequest(url, options = {}) {
    const response = await fetch(url, {
      headers: { "Content-Type": "application/json", ...(options.headers || {}) },
      ...options,
    });
    const data = await response.json().catch(() => ({}));
    if (!response.ok) {
      throw new Error(data.message || `HTTP ${response.status} from ${url}`);
    }
    return data;
  }

  // ---------- Render Metrics Snapshot ----------
  function renderStatusPill(running, connected = true) {
    const pill = el("global-status-pill");
    if (!pill) return;
    if (!connected) {
      pill.dataset.state = "error";
      setText("global-status-text", "API OFFLINE");
      return;
    }
    pill.dataset.state = running ? "running" : "stopped";
    setText("global-status-text", running ? "MONITORING LIVE" : "PAUSED");

    el("btn-start").disabled = Boolean(running);
    el("btn-stop").disabled = !running;
  }

  function renderMetrics(payload) {
    const running = Boolean(payload.running);
    renderStatusPill(running, true);

    const cfg = payload.config || {};
    if (!configLoadedIntoForm && cfg.target_host) {
      populateConfigForm(cfg);
      configLoadedIntoForm = true;
    }

    const latest = payload.latest;
    const history = Array.isArray(payload.history) ? payload.history : [];
    const errors = payload.error_counts || {};

    setText("meta-target", cfg.target_host || "—");
    setText("meta-cycles", String(payload.cycles_completed ?? 0));

    // Error counters
    setText("err-tcp", String(errors.tcp ?? 0));
    setText("err-udp", String(errors.udp ?? 0));
    setText("err-loss", String(errors.packet_loss ?? 0));
    setText("err-latency", String(errors.latency ?? 0));
    setText("err-throughput", String(errors.throughput ?? 0));
    setText("err-dns", String(errors.dns ?? 0));

    if (!latest) {
      setText("meta-availability", "—");
      setText("meta-updated", "Waiting for first cycle…");
      renderCharts(history);
      if (payload.diagnostics) renderDiagnostics(payload.diagnostics);
      return;
    }

    setText("meta-availability", fmtNum(latest.availability_percent, 1) + "%");
    setText("meta-updated", latest.timestamp_iso ? latest.timestamp_iso.split(" ")[1] : "—");

    // Alerts bar
    const alerts = Array.isArray(latest.alerts) ? latest.alerts : [];
    const alertsBox = el("alerts-container");
    if (alerts.length > 0) {
      alertsBox.innerHTML = alerts.map((a) => `<div>⚠ ${escapeHtml(a)}</div>`).join("");
      alertsBox.classList.remove("hidden");
    } else {
      alertsBox.innerHTML = "";
      alertsBox.classList.add("hidden");
    }

    // Latency card
    const lat = latest.latency || {};
    setText("val-latency-current", fmtNum(lat.current_ms, 2));
    setText("val-latency-avg", fmtNum(lat.average_ms, 2) + (lat.average_ms != null ? " ms" : ""));
    setText("val-latency-min", fmtNum(lat.min_ms, 2) + (lat.min_ms != null ? " ms" : ""));
    setText("val-latency-max", fmtNum(lat.max_ms, 2) + (lat.max_ms != null ? " ms" : ""));
    setText("val-latency-jitter", fmtNum(lat.jitter_ms, 2) + (lat.jitter_ms != null ? " ms" : ""));
    setText("val-latency-method", (lat.method || "—").toUpperCase());

    if (lat.current_ms == null) {
      setBadge("badge-latency", "UNREACHABLE", "down");
    } else if (lat.high_latency_warning) {
      setBadge("badge-latency", "HIGH LATENCY", "warn");
    } else {
      setBadge("badge-latency", "OPTIMAL", "ok");
    }

    // Packet loss card
    const pl = latest.packet_loss || {};
    const lossPct = Number(pl.loss_percent ?? 0);
    setText("val-loss-pct", fmtNum(lossPct, 1));
    setText("val-loss-sent", String(pl.packets_sent ?? 0));
    setText("val-loss-recv", String(pl.packets_received ?? 0));
    setText("val-loss-lost", String(pl.packets_lost ?? 0));
    setText("val-loss-method", (pl.method || "—").toUpperCase());

    const barLoss = el("bar-loss");
    if (barLoss) {
      barLoss.style.width = `${Math.max(0, Math.min(100, lossPct))}%`;
      barLoss.style.background =
        lossPct >= 50 ? "var(--rose)" : lossPct > (pl.warning_threshold_percent ?? 5) ? "var(--amber)" : "var(--emerald)";
    }
    if (lossPct >= 50) {
      setBadge("badge-loss", "CRITICAL", "down");
    } else if (pl.warning) {
      setBadge("badge-loss", "WARNING", "warn");
    } else {
      setBadge("badge-loss", "STABLE", "ok");
    }

    // TCP card
    const tcp = latest.tcp || {};
    const tcpEl = el("val-tcp-status");
    tcpEl.textContent = tcp.connected ? "CONNECTED" : "DISCONNECTED";
    tcpEl.className = "kpi-value status-value " + (tcp.connected ? "text-ok" : "text-down");
    setBadge("badge-tcp", tcp.connected ? "UP" : "DOWN", tcp.connected ? "ok" : "down");
    setText("val-tcp-time", tcp.connect_time_ms != null ? `${fmtNum(tcp.connect_time_ms, 2)} ms` : "—");
    setText("val-tcp-endpoint", `${tcp.target || "—"}:${tcp.port || "—"}`);
    setText("val-tcp-error", tcp.error || (tcp.resolved_ip ? `Resolved IP: ${tcp.resolved_ip}` : "No errors recorded."));

    // UDP card
    const udp = latest.udp || {};
    const udpEl = el("val-udp-status");
    udpEl.textContent = udp.connected ? "RESPONDING" : "UNREACHABLE";
    udpEl.className = "kpi-value status-value " + (udp.connected ? "text-ok" : "text-down");
    setBadge("badge-udp", udp.connected ? "UP" : "DOWN", udp.connected ? "ok" : "down");
    setText("val-udp-rtt", udp.avg_rtt_ms != null ? `${fmtNum(udp.avg_rtt_ms, 2)} ms` : "—");
    setText("val-udp-ratio", `${udp.packets_received ?? 0}/${udp.packets_sent ?? 0}`);
    setText("val-udp-missing", String(udp.packets_lost ?? 0));
    setText("val-udp-error", udp.error || `Echo endpoint: ${udp.target || "—"}:${udp.port || "—"}`);

    // Throughput card
    const tp = latest.throughput || {};
    setText("val-tp-mbps", fmtNum(tp.throughput_mbps, 2));
    setText("val-tp-mbs", fmtNum(tp.throughput_mbs, 2));
    setText("val-tp-kbps", fmtNum(tp.throughput_kbps, 1));
    setText("val-tp-dur", tp.duration_seconds ? `${fmtNum(tp.duration_seconds * 1000, 1)} ms` : "—");
    setText("val-tp-bytes", fmtBytes(tp.bytes_transferred));
    setBadge("badge-throughput", tp.success ? "MEASURED" : "FAILED", tp.success ? "ok" : "down");

    // Availability & Response Time card
    setText("val-resp-ms", fmtNum(latest.response_time_ms, 2));
    setBadge("badge-availability", latest.available ? "AVAILABLE" : "UNAVAILABLE", latest.available ? "ok" : "down");

    renderCharts(history);
    if (payload.diagnostics) {
      renderDiagnostics(payload.diagnostics);
    }
  }

  // ---------- Lightweight Offline SVG Time-Series Chart ----------
  function buildSvgLineChart(points, seriesDefs, unitLabel) {
    if (!points.length) {
      return `<div class="chart-empty">Waiting for live samples from the Python backend…</div>`;
    }

    const width = 680;
    const height = 220;
    const pad = { top: 18, right: 20, bottom: 28, left: 50 };
    const plotW = width - pad.left - pad.right;
    const plotH = height - pad.top - pad.bottom;

    let allValues = [];
    for (const def of seriesDefs) {
      for (const p of points) {
        const v = Number(p[def.key]);
        if (Number.isFinite(v) && p[def.key] !== null && p[def.key] !== undefined) {
          allValues.push(v);
        }
      }
    }
    if (!allValues.length) {
      return `<div class="chart-empty">No numeric data recorded yet.</div>`;
    }

    let maxVal = Math.max(...allValues, 1);
    maxVal = maxVal * 1.15;
    const minVal = 0;
    const span = Math.max(maxVal - minVal, 0.001);

    const xFor = (i) =>
      points.length === 1 ? pad.left + plotW / 2 : pad.left + (i / (points.length - 1)) * plotW;
    const yFor = (v) => pad.top + plotH - ((v - minVal) / span) * plotH;

    // Horizontal grid lines
    let gridSvg = "";
    const steps = 4;
    for (let s = 0; s <= steps; s++) {
      const val = minVal + (span * s) / steps;
      const y = yFor(val);
      gridSvg += `<line x1="${pad.left}" y1="${y.toFixed(1)}" x2="${width - pad.right}" y2="${y.toFixed(1)}" stroke="#1e2d4a" stroke-dasharray="3 4" />`;
      gridSvg += `<text x="${pad.left - 8}" y="${(y + 4).toFixed(1)}" text-anchor="end" fill="#607596" font-size="10" font-family="ui-monospace, monospace">${val >= 10 ? val.toFixed(0) : val.toFixed(1)}</text>`;
    }

    // X-axis labels (first, middle, last)
    const labelIndices = new Set([0, Math.floor((points.length - 1) / 2), points.length - 1]);
    let xLabelsSvg = "";
    for (const idx of labelIndices) {
      const p = points[idx];
      if (!p) continue;
      xLabelsSvg += `<text x="${xFor(idx).toFixed(1)}" y="${height - 8}" text-anchor="middle" fill="#607596" font-size="10" font-family="ui-monospace, monospace">${escapeHtml(p.label || "")}</text>`;
    }

    // Series paths & dots
    let seriesSvg = "";
    for (const def of seriesDefs) {
      const coords = [];
      points.forEach((p, idx) => {
        const raw = p[def.key];
        if (raw === null || raw === undefined) return;
        const val = Number(raw);
        if (!Number.isFinite(val)) return;
        coords.push({ x: xFor(idx), y: yFor(val), val, label: p.label || "" });
      });
      if (!coords.length) continue;

      if (coords.length > 1) {
        const d = coords
          .map((c, i) => `${i === 0 ? "M" : "L"}${c.x.toFixed(1)},${c.y.toFixed(1)}`)
          .join(" ");
        if (def.fill) {
          const areaD = `${d} L${coords[coords.length - 1].x.toFixed(1)},${(pad.top + plotH).toFixed(1)} L${coords[0].x.toFixed(1)},${(pad.top + plotH).toFixed(1)} Z`;
          seriesSvg += `<path d="${areaD}" fill="${def.fill}" opacity="0.14" />`;
        }
        seriesSvg += `<path d="${d}" fill="none" stroke="${def.color}" stroke-width="2.2" stroke-linejoin="round" stroke-linecap="round" />`;
      }

      const last = coords[coords.length - 1];
      seriesSvg += `<circle cx="${last.x.toFixed(1)}" cy="${last.y.toFixed(1)}" r="4" fill="${def.color}" stroke="#080d18" stroke-width="1.5">
        <title>${escapeHtml(def.name)}: ${last.val.toFixed(2)} ${escapeHtml(unitLabel)} (${escapeHtml(last.label)})</title>
      </circle>`;
    }

    return `<svg class="chart-svg" viewBox="0 0 ${width} ${height}" preserveAspectRatio="none" role="img">
      ${gridSvg}
      ${seriesSvg}
      ${xLabelsSvg}
    </svg>`;
  }

  function renderCharts(history) {
    const latContainer = el("chart-latency");
    if (latContainer) {
      latContainer.innerHTML = buildSvgLineChart(
        history,
        [
          { key: "latency_avg_ms", name: "Avg Latency", color: "#818cf8" },
          { key: "latency_ms", name: "Current Latency", color: "#22d3ee", fill: "#22d3ee" },
        ],
        "ms"
      );
    }

    const tpContainer = el("chart-throughput");
    if (tpContainer) {
      tpContainer.innerHTML = buildSvgLineChart(
        history,
        [
          { key: "throughput_mbps", name: "Throughput", color: "#34d399", fill: "#34d399" },
          { key: "packet_loss_percent", name: "Packet Loss", color: "#fb7185" },
        ],
        ""
      );
    }
  }

  // ---------- Render Diagnostics ----------
  function renderDiagnostics(report) {
    if (!report) return;
    const status = report.overall_status || "UNKNOWN";
    const tone = status === "HEALTHY" ? "ok" : status === "DEGRADED" ? "warn" : "down";
    setBadge("badge-diag", status, tone);
    setText("diag-subtitle", `Last run: ${report.timestamp_iso || "—"} · Target: ${report.target_host || "—"}`);

    const dns = report.dns_check || {};
    const targetDns = report.target_dns || {};
    const ports = Array.isArray(report.ports) ? report.ports : [];
    const iface = report.interfaces || {};
    const issues = Array.isArray(report.issues) ? report.issues : [];

    const portsHtml = ports.length
      ? ports
          .map(
            (p) =>
              `<span class="port-pill ${p.open ? "open" : "closed"}">${p.port} · ${
                p.open ? "OPEN" : "CLOSED"
              }${p.connect_time_ms != null ? ` (${p.connect_time_ms.toFixed(1)}ms)` : ""}</span>`
          )
          .join("")
      : `<span class="diag-kv">No ports checked.</span>`;

    const issuesHtml = issues.length
      ? issues.map((i) => `<div class="diag-kv text-warn">• ${escapeHtml(i)}</div>`).join("")
      : `<div class="diag-kv text-ok">All automated checks passed.</div>`;

    el("diag-content").innerHTML = `
      <div class="diag-box">
        <h3>DNS &amp; Reachability</h3>
        <div class="diag-kv">Target: ${escapeHtml(report.target_host || "—")} (${report.reachable ? "REACHABLE" : "UNREACHABLE"})</div>
        <div class="diag-kv">Target IPs: ${escapeHtml((targetDns.ip_addresses || []).join(", ") || "None")}</div>
        <div class="diag-kv">DNS Check (${escapeHtml(dns.hostname || "—")}): ${dns.resolved ? "OK" : "FAIL"}${
          dns.resolution_time_ms != null ? ` · ${dns.resolution_time_ms} ms` : ""
        }</div>
        <div style="margin-top:8px;">${issuesHtml}</div>
      </div>

      <div class="diag-box">
        <h3>TCP Port Availability</h3>
        <div class="port-list">${portsHtml}</div>
      </div>

      <div class="diag-box">
        <h3>Network Interfaces (${escapeHtml(iface.command || "socket")})</h3>
        <div class="diag-kv">Host: ${escapeHtml(iface.hostname || "—")} (${escapeHtml(iface.platform || "—")})</div>
        <div class="diag-kv">Local IPs: ${escapeHtml((iface.local_ips || []).join(", ") || "—")}</div>
        <pre class="iface-pre">${escapeHtml(iface.summary || "")}</pre>
      </div>
    `;
  }

  // ---------- Config Form ----------
  function populateConfigForm(cfg) {
    if (!cfg) return;
    el("cfg-target-host").value = cfg.target_host ?? "127.0.0.1";
    el("cfg-tcp-port").value = cfg.tcp_port ?? 9998;
    el("cfg-udp-host").value = cfg.udp_target_host ?? "127.0.0.1";
    el("cfg-udp-port").value = cfg.udp_port ?? 9999;
    el("cfg-interval").value = cfg.monitor_interval_seconds ?? 5;
    el("cfg-latency-warn").value = cfg.latency_warning_ms ?? 100;
    el("cfg-loss-warn").value = cfg.packet_loss_warning_percent ?? 5;
    el("cfg-latency-mode").value = cfg.latency_mode ?? "auto";
  }

  // ---------- Data Fetching ----------
  async function fetchMetrics() {
    try {
      const data = await apiRequest("/api/metrics");
      renderMetrics(data);
    } catch (err) {
      renderStatusPill(false, false);
      console.error("Failed to fetch metrics:", err);
    }
  }

  async function fetchLogs() {
    const level = el("log-level-filter").value || "ALL";
    try {
      const data = await apiRequest(`/api/logs?limit=80&level=${encodeURIComponent(level)}`);
      const out = el("logs-output");
      if (data.logs && data.logs.length > 0) {
        out.textContent = data.logs.join("\n");
        out.scrollTop = out.scrollHeight;
      } else {
        out.textContent = `No log entries found for level "${level}".`;
      }
    } catch (err) {
      el("logs-output").textContent = `Unable to load logs: ${err.message}`;
    }
  }

  // ---------- Event Wiring ----------
  function bindEvents() {
    el("btn-start").addEventListener("click", async () => {
      try {
        const res = await apiRequest("/api/monitoring/start", { method: "POST" });
        showToast(res.message || "Monitoring started.");
        await fetchMetrics();
      } catch (err) {
        showToast(err.message, true);
      }
    });

    el("btn-stop").addEventListener("click", async () => {
      try {
        const res = await apiRequest("/api/monitoring/stop", { method: "POST" });
        showToast(res.message || "Monitoring stopped.");
        await fetchMetrics();
      } catch (err) {
        showToast(err.message, true);
      }
    });

    el("btn-refresh").addEventListener("click", async () => {
      const btn = el("btn-refresh");
      btn.disabled = true;
      btn.textContent = "↻ Refreshing…";
      try {
        const res = await apiRequest("/api/monitoring/refresh", { method: "POST" });
        if (res.data) renderMetrics(res.data);
        await fetchLogs();
        showToast("Live metrics refreshed.");
      } catch (err) {
        showToast(err.message, true);
      } finally {
        btn.disabled = false;
        btn.textContent = "↻ Refresh Metrics";
      }
    });

    el("btn-diagnostics").addEventListener("click", async () => {
      const btn = el("btn-diagnostics");
      btn.disabled = true;
      btn.textContent = "Running…";
      try {
        const res = await apiRequest("/api/diagnostics/run", { method: "POST" });
        renderDiagnostics(res.report);
        await fetchLogs();
        showToast(`Diagnostics complete: ${res.report?.overall_status || "DONE"}`);
      } catch (err) {
        showToast(err.message, true);
      } finally {
        btn.disabled = false;
        btn.textContent = "🩺 Run Diagnostics";
      }
    });

    el("btn-toggle-config").addEventListener("click", () => {
      el("config-panel").classList.toggle("hidden");
    });

    el("btn-cancel-config").addEventListener("click", () => {
      el("config-panel").classList.add("hidden");
    });

    el("config-form").addEventListener("submit", async (e) => {
      e.preventDefault();
      const payload = {
        target_host: el("cfg-target-host").value.trim(),
        tcp_port: Number(el("cfg-tcp-port").value),
        udp_target_host: el("cfg-udp-host").value.trim(),
        udp_port: Number(el("cfg-udp-port").value),
        monitor_interval_seconds: Number(el("cfg-interval").value),
        latency_warning_ms: Number(el("cfg-latency-warn").value),
        packet_loss_warning_percent: Number(el("cfg-loss-warn").value),
        latency_mode: el("cfg-latency-mode").value,
      };
      try {
        const res = await apiRequest("/api/config", {
          method: "POST",
          body: JSON.stringify(payload),
        });
        showToast(res.message || "Configuration saved.");
        el("config-panel").classList.add("hidden");
        await apiRequest("/api/monitoring/refresh", { method: "POST" });
        await fetchMetrics();
      } catch (err) {
        showToast(err.message, true);
      }
    });

    el("log-level-filter").addEventListener("change", fetchLogs);
    el("btn-refresh-logs").addEventListener("click", fetchLogs);

    // Highlight active section nav links
    document.querySelectorAll(".nav-links a[href^='#']").forEach((link) => {
      link.addEventListener("click", () => {
        document.querySelectorAll(".nav-links a").forEach((a) => a.classList.remove("active"));
        link.classList.add("active");
      });
    });
  }

  // ---------- Bootstrap ----------
  bindEvents();
  fetchMetrics();
  fetchLogs();
  pollTimer = setInterval(() => {
    fetchMetrics();
    fetchLogs();
  }, POLL_INTERVAL_MS);

  window.addEventListener("beforeunload", () => {
    if (pollTimer) clearInterval(pollTimer);
  });
})();
