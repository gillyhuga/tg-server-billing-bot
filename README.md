# Telegram Server, Security & Cloud Billing Monitor Bot

A lightweight, modular Python Telegram bot (Master + Agent architecture) for monitoring Linux servers, blocking SSH brute-force attacks, and tracking **Google Cloud (GCP)** and **Oracle Cloud (OCI)** billing from a single Telegram bot.

## Features

- **1-Bot Multi-Server Architecture (Master + Agent):**
  - **Master (`BOT_MODE=master`):** Handles all Telegram commands, interactive menus, cloud billing, and remote agent watchdog.
  - **Agent (`BOT_MODE=agent`):** Lightweight HTTP agent for additional servers (no Telegram polling conflict) with local security auto-blocking and direct alerts.
- **Interactive Telegram Menu (`/menu` / `/start`):**
  - View server status (CPU, RAM, Swap, Disk, Network, Load, Uptime) and top RAM processes across all servers.
  - Add, remove, and test remote agent servers directly from Telegram.
  - Adjust CPU/RAM/Disk thresholds, billing auto-shutdown limits, and module toggles live without SSH.
- **Cloud Billing & Cost Forecasting (`/billing`):**
  - **Google Cloud (GCP):** Queries BigQuery Billing Export for Gross usage, Credits/Free Tier discounts, Net MTD cost, Daily Average, Estimated Month-End cost, and per-service pricing.
  - **Oracle Cloud (OCI):** Queries OCI Usage API for MTD cost, Always Free status, Estimated Month-End cost, and active service breakdown.
- **Billing Guard (Mode 1 Auto-Shutdown):**
  - Periodically checks GCP & OCI net costs against user-configured limits.
  - Triggers a 5-minute countdown alert with **Cancel Auto-Shutdown** and **Shutdown Now** buttons before executing a graceful host shutdown (`systemctl poweroff`).
- **Host Security & Intrusion Detection (`/security`):**
  - Tails `/var/log/auth.log` incrementally for SSH brute-force / spam attacks and auto-blocks offending IPs via `iptables DROP`.
  - Enriches alerts with attacker geolocation, cloud/VPS provider (GCP, OCI, AWS, DigitalOcean, Hetzner, etc.), ASN, network type (`VPS/Datacenter`, `VPN/Proxy`, `ISP/Residential`), and rDNS.
  - Sends immediate notifications on successful SSH logins (`[SSH LOGIN]`) and unauthorized Telegram bot access.
  - Persistent blocked IP list & whitelist with `/block`, `/unblock`, and `/whitelist` commands across all servers.
- **Watchdog & Low Footprint:**
  - Automatically pings remote agents and alerts on `SERVER DOWN` / `SERVER ONLINE` transitions.
  - ~45–65 MB RAM per container with Docker log rotation capped at 30 MB (`10m` × 3 files).

---

## Project Structure

```text
.
├── bot.py                        # Entry point (dispatches Master or Agent mode)
├── agent.py                      # Lightweight HTTP Agent + local security/resource alerts
├── config.py                     # Environment config loader + auto cloud detection
├── storage/
│   └── state.py                  # Persistent JSON stores (servers.json, runtime_settings.json)
├── providers/
│   ├── base.py                   # BillingProvider interface & cost forecast formatter
│   ├── server.py                 # Host metrics & top processes (psutil)
│   ├── gcp_billing.py            # GCP BigQuery billing provider
│   ├── oci_billing.py            # OCI Usage API billing provider
│   ├── security.py               # AuthLogMonitor, FirewallManager (iptables), IP source lookup
│   ├── remote_agent.py           # Master-to-Agent HTTP client
│   └── power.py                  # Graceful host shutdown helper
├── handlers/
│   ├── auth.py                   # Admin ID whitelist & unauthorized access alert
│   ├── menu.py                   # Interactive InlineKeyboard menu & guided input flows
│   ├── commands.py               # Slash commands (/start, /menu, /status, /top, /billing, etc.)
│   ├── security_commands.py      # Multi-server /security, /block, /unblock, /whitelist
│   ├── alerts.py                 # Resource alerts, security log polling, & remote watchdog
│   └── billing_guard.py          # Billing Guard Mode 1 (countdown + cancel + auto-shutdown)
├── Dockerfile
├── docker-compose.yml
├── install-docker.sh             # Interactive Docker installer (Master or Agent)
├── install.sh                    # Native Python venv + systemd installer
├── update.sh                     # Native updater script
├── requirements.txt
└── .env.example
```

---

## Quick Installation

Prepare your **Telegram Bot Token** (from `@BotFather`) and **Admin User ID** (from `@userinfobot`).

### Option A — Docker (Recommended)

Run on your **Master server** (choose `1` Master) and on any **additional server** (choose `2` Agent):

```bash
git clone https://github.com/gillyhuga/tg-server-billing-bot.git ~/tg-monitor && bash ~/tg-monitor/install-docker.sh
```

> **Tip (Private Networking with Tailscale):** Install [Tailscale](https://tailscale.com) on both Master and Agent servers, then set `AGENT_HOST=<AGENT_TAILSCALE_IP>` in the Agent's `.env` so port `9100` is never exposed to the public internet.

To register an Agent in Telegram:
1. Send `/menu` → **Manage Servers** → **+ Add Server**.
2. Paste the line printed by the Agent installer:
   ```text
   Oracle-Cloud | http://<TAILSCALE_IP>:9100 | <AGENT_SECRET>
   ```
   *(Your secret message is automatically deleted from chat after saving.)*

### Option B — Native Python (`venv` + `systemd`)

```bash
git clone https://github.com/gillyhuga/tg-server-billing-bot.git ~/tg-monitor && bash ~/tg-monitor/install.sh
```

---

## Telegram Commands

| Command | Description |
| :--- | :--- |
| `/menu` or `/start` | Open the interactive button menu |
| `/status` | Check CPU, RAM, Swap, Disk, Network & Uptime across all servers |
| `/top` | Show top 5 RAM-consuming processes across all servers |
| `/billing` | Show GCP & OCI billing, Free Tier status, daily average & month-end estimate |
| `/security` | Show security status, whitelist & blocked IPs across all servers |
| `/block <IP> [reason]` | Block an IP on all servers (or `/block <Server> <IP> [reason]`) |
| `/unblock <IP>` | Unblock an IP on all servers (or `/unblock <Server> <IP>`) |
| `/whitelist <IP>` | Add an IP to the whitelist on all servers |
| `/servers` | List and manage registered remote agent servers |
| `/add_server <Name> <URL> <Secret>` | Register a remote agent server in one command |
| `/del_server <Name>` | Remove a registered remote agent server |
| `/set_alert <cpu\|ram\|disk> <pct>` | Update resource alert threshold (10–99) |
| `/set_billing_limit <gcp\|oci> <usd>` | Update Billing Guard auto-shutdown limit (`0` to disable) |
| `/cancel` | Cancel an active interactive input prompt |

---

## Cloud Billing Setup (Master Server Only)

### Google Cloud (GCP)
1. In **GCP Console → Billing → Billing export → BigQuery export**, enable **Standard usage cost** into a dataset (e.g., `billing_export`).
2. Create a **Service Account** with roles `BigQuery Data Viewer` and `BigQuery Job User`, and download its JSON key.
3. Save the key to `~/tg-monitor/secrets/gcp-key.json` and secure permissions:
   ```bash
   chmod 600 ~/tg-monitor/secrets/gcp-key.json
   ```
4. Set in `~/tg-monitor/.env`:
   ```env
   GCP_ENABLED=true
   GCP_KEY_PATH=/app/secrets/gcp-key.json
   GCP_BILLING_TABLE=PROJECT_ID.billing_export.gcp_billing_export_v1_XXXXXX
   ```
5. Apply changes:
   ```bash
   cd ~/tg-monitor && sudo docker compose up -d
   ```

### Oracle Cloud (OCI)
1. In **OCI Console → My Profile → API Keys → Add API Key**, generate and download the private key (`.pem`) and copy the configuration preview.
2. Ensure your user/group has the IAM policy:
   ```text
   Allow group <group-name> to read usage-reports in tenancy
   ```
3. Save the private key to `~/tg-monitor/secrets/oci/oci_api_key.pem` and the config to `~/tg-monitor/secrets/oci/config` with `key_file=/app/secrets/oci/oci_api_key.pem`.
4. Secure permissions and enable in `~/tg-monitor/.env`:
   ```bash
   chmod 600 ~/tg-monitor/secrets/oci/*
   ```
   ```env
   OCI_ENABLED=true
   OCI_CONFIG_PATH=/app/secrets/oci/config
   ```
5. Apply changes:
   ```bash
   cd ~/tg-monitor && sudo docker compose up -d
   ```

---

## Maintenance

- **Update to latest version (Docker):**
  ```bash
  cd ~/tg-monitor && git pull && sudo docker compose up -d --build
  ```
- **View container logs:**
  ```bash
  sudo docker logs -f tg-monitor
  ```
- **Reload `.env` changes:**
  ```bash
  cd ~/tg-monitor && sudo docker compose up -d
  ```
