# Low-Latency Network Monitoring and Performance Analyzer

A real-time, Linux-ready network monitoring and observability platform built with **Python socket programming, Flask, multi-threading, Bash automation, Prometheus, and Grafana**.

Designed to run reliably on **Ubuntu Linux** and **Ubuntu via WSL**, with built-in controlled local test servers so every metric (latency, packet loss, TCP, UDP, throughput) is **genuinely measured** out of the box—no fake data, no paid APIs, and no internet requirement for local demos.

---

## 1. Project Introduction

**NetPulse Analyzer (Low-Latency Network Monitoring and Performance Analyzer)** continuously measures network health and connectivity across TCP, UDP, DNS, and throughput paths. It exposes real-time telemetry through:

- A **REST API & dark-themed NOC Web Dashboard** (`http://localhost:8000/`)
- A **Prometheus scrape endpoint** (`http://localhost:8000/metrics`)
- A pre-built **Grafana Dashboard** (`grafana/dashboard.json`) with alerting rules (`prometheus/alerts.yml`)
- **Automated Bash & Python diagnostic scripts** that log actionable reports to `logs/`

---

## 2. Problem Statement

When a network slows down or drops packets, engineers often rely on isolated manual commands (`ping`, `curl`, `ss`, `dig`) without historical visibility or automated alerts. Beginners and small teams need a lightweight, self-contained system that:

- Measures real latency, jitter, packet loss, TCP/UDP reachability, and throughput continuously.
- Detects spikes and connectivity failures automatically without crashing.
- Visualizes both live status and historical trends cleanly in Grafana and a browser dashboard.

---

## 3. Project Objectives

1. Measure current, average, minimum, maximum latency, and jitter in milliseconds.
2. Detect packet loss across multiple probes with configurable warning thresholds.
3. Validate **TCP connectivity** and handshake duration using raw Python sockets.
4. Validate **UDP connectivity** using sequence-numbered datagrams and a controlled UDP echo server.
5. Measure **TCP throughput** in KB/s, MB/s, and Mbps over a controlled data transfer.
6. Run **automated Python and Bash diagnostics** (DNS, reachability, TCP ports, interfaces, logs).
7. Export Prometheus-compatible metrics and visualize them on a live Grafana dashboard.
8. Provide a dark-themed web UI backed solely by live backend measurements.

---

## 4. Technologies Used

| Layer | Technologies |
| --- | --- |
| Backend | Python 3, `socket`, `threading`, `subprocess`, Flask, `prometheus-client` |
| Frontend | HTML5, CSS3, Vanilla JavaScript (offline SVG live charts, zero CDN deps) |
| Automation & OS | Ubuntu Linux / WSL, Bash scripting (`ip`, `ss`, `getent`, `ping`, `curl`) |
| Monitoring | Prometheus (`prom/prometheus`), Grafana (`grafana/grafana`), PromQL |
| Testing | `pytest` with ephemeral localhost TCP & UDP controlled test servers |
| Tooling | VS Code, Git, GitHub, Linux Terminal, optional Docker Compose |

---

## 5. System Architecture

```text
+-------------------------------------------------------------------+
|                   Python Backend (backend/app.py)                 |
|  - Background Monitoring Thread (network_monitor.py)              |
|  - Latency / Packet Loss / TCP / UDP / Throughput / Diagnostics   |
|  - Built-in Controlled Test Servers (UDP :9999, TCP :9998)        |
+------------------+------------------------+-----------------------+
                   |                        |
                   | HTTP JSON API          | Prometheus /metrics (:8000)
                   v                        v
   +---------------------------+    +----------------------+
   |   Web Dashboard (:8000/)  |    |  Prometheus (:9090)  |
   |   HTML / CSS / JS + SVG   |    |  5s scrape + TSDB    |
   +---------------------------+    +----------+-----------+
                                               |
                                               | PromQL queries
                                               v
                                    +----------------------+
                                    |    Grafana (:3000)   |
                                    |   10 Live Panels     |
                                    +----------------------+

   Bash Automation (scripts/*.sh) ---> logs/monitor.log, logs/diagnostics.log
```

### Module Responsibilities

| File | Responsibility |
| --- | --- |
| `backend/config.py` | Loads `.env`/environment config with safe defaults and input validation. |
| `backend/tcp_monitor.py` | Raw TCP socket handshake probe returning connect latency & classified errors. |
| `backend/udp_monitor.py` | Controlled `UDPEchoServer` + sequence-numbered UDP probe client (`seq`, `run_id`). |
| `backend/latency_monitor.py` | Rolling latency analyzer (TCP handshake + ICMP `ping` fallback), min/max/avg/jitter, spike warnings. |
| `backend/packet_loss.py` | Multi-probe packet loss calculator (`udp`/`tcp`/`icmp`) with warning thresholds. |
| `backend/throughput.py` | Controlled `TCPThroughputServer` + client calculating KB/s, MB/s, and Mbps. |
| `backend/diagnostics.py` | Automated DNS, reachability, TCP port availability, and interface diagnostics. |
| `backend/network_monitor.py` | Thread-safe orchestrator updating rolling history, logs, and Prometheus metrics. |
| `backend/app.py` | Flask server exposing `/`, `/metrics`, and all `/api/*` control endpoints. |
| `backend/test_servers.py` | Standalone launcher for local UDP Echo and TCP Throughput test servers. |

---

## 6. Project Folder Structure

```text
network-monitoring-analyzer/
├── backend/
│   ├── __init__.py
│   ├── app.py
│   ├── config.py
│   ├── network_monitor.py
│   ├── latency_monitor.py
│   ├── packet_loss.py
│   ├── tcp_monitor.py
│   ├── udp_monitor.py
│   ├── throughput.py
│   ├── diagnostics.py
│   ├── test_servers.py
│   └── requirements.txt
├── frontend/
│   ├── index.html
│   ├── style.css
│   └── script.js
├── scripts/
│   ├── start_monitoring.sh
│   ├── stop_monitoring.sh
│   ├── network_diagnostics.sh
│   └── check_connectivity.sh
├── prometheus/
│   ├── prometheus.yml
│   ├── prometheus.docker.yml
│   └── alerts.yml
├── grafana/
│   ├── dashboard.json
│   └── provisioning/
│       ├── datasources/prometheus.yml
│       └── dashboards/dashboard.yml
├── logs/
│   └── .gitkeep
├── tests/
│   ├── __init__.py
│   ├── test_latency_monitor.py
│   ├── test_packet_loss.py
│   ├── test_tcp_monitor.py
│   ├── test_udp_monitor.py
│   ├── test_throughput.py
│   ├── test_diagnostics.py
│   └── test_api_and_metrics.py
├── .env.example
├── .gitignore
├── docker-compose.yml
└── README.md
```

---

## 7. Installation Instructions

Clone or copy this project into your workspace (for example, inside Ubuntu/WSL):

```bash
cd ~/network-monitoring-analyzer
cp .env.example .env
```

Make the Bash scripts executable:

```bash
chmod +x scripts/*.sh
```

> **Note for Windows/WSL users:** If you copied `.sh` files from Windows and see a `\r: command not found` error, convert line endings once with:
> `sed -i 's/\r$//' scripts/*.sh`

---

## 8. Ubuntu / WSL Setup Instructions

Install Python, virtual environments, and standard Linux networking utilities:

```bash
sudo apt update
sudo apt install -y python3 python3-venv python3-pip iputils-ping iproute2 dnsutils curl
```

*(If you are on Windows and haven't enabled WSL yet, open PowerShell as Administrator and run `wsl --install`, then reboot and open Ubuntu.)*

---

## 9. Python Dependency Installation

Create and activate a virtual environment, then install dependencies:

```bash
cd ~/network-monitoring-analyzer
python3 -m venv .venv
source .venv/bin/activate
pip install --upgrade pip
pip install -r backend/requirements.txt
```

---

## 10. Prometheus Configuration

All required metrics are exported at **`http://localhost:8000/metrics`**:

- `network_latency_ms`
- `network_packet_loss_percent`
- `network_throughput_mbps`
- `network_tcp_connection_status`
- `network_udp_connection_status`
- `network_availability`
- `network_response_time_ms`

Additional companion metrics include:
`network_latency_avg_ms`, `network_latency_min_ms`, `network_latency_max_ms`, `network_jitter_ms`, `network_throughput_kbps`, `network_throughput_mbs`, `network_availability_percent`, and `network_errors_total{type="..."}`.

### Option A — Native Prometheus on Ubuntu / WSL

```bash
sudo apt install -y prometheus
# Or run directly using the project's config file:
prometheus --config.file=prometheus/prometheus.yml
```

Open **`http://localhost:9090`**, go to **Status → Targets**, and verify `network_monitor` shows **UP**.

### Option B — Quick Docker Compose Stack (Prometheus + Grafana together)

```bash
docker compose up -d
```

> Docker Compose automatically mounts `prometheus/prometheus.docker.yml` (which scrapes `host.docker.internal:8000`) and auto-provisions Grafana with `grafana/dashboard.json`!

---

## 11. Grafana Configuration

1. Open **`http://localhost:3000`** (default login: `admin` / `admin`).
2. If using **Option B (Docker Compose)**, both the **Prometheus data source** and the **Low-Latency Network Monitoring Dashboard** are **auto-provisioned** under the *Network Monitoring* folder.
3. If installing **Grafana natively on Ubuntu**:
   - **Connections → Data sources → Add data source → Prometheus**
   - URL: `http://localhost:9090` → **Save & test**
   - **Dashboards → New → Import → Upload JSON file** → select `grafana/dashboard.json`

### Included Grafana Panels

1. Current Network Latency (`stat`)
2. Average Network Latency — 5m PromQL `avg_over_time` (`stat`)
3. Packet Loss Percentage (`gauge`)
4. TCP Connectivity Status — `UP` / `DOWN` (`stat`)
5. UDP Connectivity Status — `UP` / `DOWN` (`stat`)
6. Network Throughput (`timeseries`, Mbps)
7. Network Availability — `AVAILABLE` / `UNAVAILABLE` (`stat`)
8. Network Performance Over Time (multi-series latency, avg, response time, packet loss)
9. Network Error Statistics (`bargauge` by error type)
10. Availability % & Latency Jitter (`stat`)

---

## 12. Commands to Execute the Application

### Start with Bash automation (Recommended)

```bash
./scripts/start_monitoring.sh
```

### Or start directly in the foreground (great for watching live logs)

```bash
source .venv/bin/activate
python3 backend/app.py
```

### Open the interfaces

- **Web Dashboard:** `http://localhost:8000/`
- **Prometheus Metrics:** `http://localhost:8000/metrics`
- **Health Check:** `http://localhost:8000/api/health`
- **Prometheus UI:** `http://localhost:9090/`
- **Grafana UI:** `http://localhost:3000/`

### Stop the monitoring backend cleanly

```bash
./scripts/stop_monitoring.sh
```

### Run automated Bash diagnostics & connectivity checks

```bash
./scripts/network_diagnostics.sh 127.0.0.1 localhost
./scripts/check_connectivity.sh 127.0.0.1 9998
# Test an external host:
./scripts/check_connectivity.sh google.com 443
```

---

## 13. Testing Instructions

### Run the automated pytest suite

```bash
source .venv/bin/activate
pytest -v
```

### Manual test using standalone controlled servers

```bash
# Terminal 1: launch controlled UDP Echo (:9999) and TCP Throughput (:9998) servers
python3 backend/test_servers.py --host 127.0.0.1 --udp-port 9999 --tcp-port 9998

# Terminal 2: verify Prometheus metrics output
curl http://localhost:8000/metrics | grep "^network_"

# Terminal 3: test manual API controls
curl -X POST http://localhost:8000/api/monitoring/refresh
curl -X POST http://localhost:8000/api/diagnostics/run
```

### Simulate a failure safely (great interview demo!)

Click **⚙ Configure** in the dashboard, change **TCP Port** to `9991` (a closed port), and click **Save Settings**. Watch the dashboard and Grafana immediately report `TCP DOWN`, increment `network_errors_total{type="tcp"}`, display the alert banner, and keep running smoothly without crashing!

---

## 14. Expected Output

- **Terminal / `logs/monitor.log`:**
  ```text
  2026-12-22 22:00:01 [INFO] udp_monitor: UDP echo server listening on 127.0.0.1:9999
  2026-12-22 22:00:01 [INFO] throughput: TCP throughput server listening on 127.0.0.1:9998
  2026-12-22 22:00:02 [INFO] network_monitor: Cycle 1 OK | target=127.0.0.1 latency=0.32ms loss=0.0% tcp=UP udp=UP tp=2450.15 Mbps
  ```
- **`curl http://localhost:8000/metrics`:**
  ```text
  network_latency_ms{target="127.0.0.1"} 0.32
  network_packet_loss_percent{target="127.0.0.1"} 0.0
  network_throughput_mbps{target="127.0.0.1"} 2450.15
  network_tcp_connection_status{target="127.0.0.1"} 1.0
  network_udp_connection_status{target="127.0.0.1"} 1.0
  network_availability{target="127.0.0.1"} 1.0
  network_response_time_ms{target="127.0.0.1"} 0.32
  ```
- **Web Dashboard:** Dark-themed NOC view displaying live KPI cards, pulsing `MONITORING LIVE` badge, updating SVG line charts, TCP/UDP port badges, and live logs.
- **Grafana Dashboard:** All 10 panels updating automatically every 5 seconds.

---

## 15. Future Enhancements

- Multi-target monitoring profiles (monitor multiple hosts simultaneously from YAML/JSON).
- Alertmanager integration for Slack, Email, or Discord failure notifications.
- Persistent SQLite/PostgreSQL historical event log alongside Prometheus TSDB.
- Traceroute / hop-by-hop latency visualization (`mtr` integration).
- TLS/SSL certificate expiry monitoring and HTTP/HTTPS status probes.
- Kubernetes Helm chart / systemd unit file for production Linux deployments.
