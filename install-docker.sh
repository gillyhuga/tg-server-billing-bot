#!/usr/bin/env bash
set -euo pipefail

APP_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"

echo "========================================================"
echo "  Installer Docker — Bot Telegram Monitor (Master/Agent)"
echo "========================================================"
echo "Lokasi instalasi: ${APP_DIR}"
echo ""

# Pastikan Docker tersedia
if ! command -v docker >/dev/null 2>&1; then
  echo "-> Docker belum terpasang. Menginstall Docker..."
  curl -fsSL https://get.docker.com | sudo sh
  sudo usermod -aG docker "${USER}" || true
fi

DOCKER_CMD="docker"
if ! docker info >/dev/null 2>&1; then
  DOCKER_CMD="sudo docker"
fi

echo "Pilih mode instalasi:"
echo "  1) Master Bot (Server utama penerima command Telegram + Billing + Watchdog)"
echo "  2) Agent      (Server tambahan yang dipantau oleh Master, misal Oracle Cloud)"
read -rp "Pilihan [1]: " MODE_CHOICE </dev/tty
MODE_CHOICE=${MODE_CHOICE:-1}

if [[ "${MODE_CHOICE}" == "2" ]]; then
  BOT_MODE="agent"
else
  BOT_MODE="master"
fi

read -rp "1. Masukkan TELEGRAM_BOT_TOKEN: " BOT_TOKEN </dev/tty
read -rp "2. Masukkan TELEGRAM_ADMIN_ID (angka): " ADMIN_ID </dev/tty

if [[ "${BOT_MODE}" == "agent" ]]; then
  read -rp "3. Nama Server [Oracle-Cloud]: " SERVER_NAME </dev/tty
  SERVER_NAME=${SERVER_NAME:-Oracle-Cloud}
  read -rp "4. Port HTTP Agent [9100]: " AGENT_PORT </dev/tty
  AGENT_PORT=${AGENT_PORT:-9100}
  DEFAULT_SECRET="$(tr -dc 'A-Za-z0-9' </dev/urandom | head -c 24 || echo 'ChangeMeSecret123')"
  read -rp "5. AGENT_SECRET (Enter untuk acak otomatis): " AGENT_SECRET </dev/tty
  AGENT_SECRET=${AGENT_SECRET:-$DEFAULT_SECRET}
  GCP_ENABLED="false"
  GCP_TABLE=""
  OCI_ENABLED="false"
  OCI_TENANCY=""
else
  read -rp "3. Nama Server Master [GCP-Monitor]: " SERVER_NAME </dev/tty
  SERVER_NAME=${SERVER_NAME:-GCP-Monitor}
  AGENT_PORT="9100"
  AGENT_SECRET=""

  read -rp "4. Aktifkan GCP Billing sekarang? (y/n) [n]: " ENABLE_GCP </dev/tty
  if [[ "${ENABLE_GCP}" =~ ^[Yy]$ ]]; then
    GCP_ENABLED="true"
    read -rp "   Nama tabel BigQuery (project.dataset.gcp_billing_export_v1_xxx): " GCP_TABLE </dev/tty
  else
    GCP_ENABLED="false"
    GCP_TABLE=""
  fi

  read -rp "5. Aktifkan Oracle Cloud (OCI) Billing sekarang? (y/n) [n]: " ENABLE_OCI </dev/tty
  if [[ "${ENABLE_OCI}" =~ ^[Yy]$ ]]; then
    OCI_ENABLED="true"
    read -rp "   OCI Tenancy OCID (opsional, Enter jika ikut file config): " OCI_TENANCY </dev/tty
  else
    OCI_ENABLED="false"
    OCI_TENANCY=""
  fi
fi

mkdir -p "${APP_DIR}/secrets/oci"
chmod 700 "${APP_DIR}/secrets" "${APP_DIR}/secrets/oci"

echo ""
echo "-> Menulis file konfigurasi ${APP_DIR}/.env (mode: ${BOT_MODE})..."
cat << EOF > "${APP_DIR}/.env"
BOT_MODE=${BOT_MODE}
TELEGRAM_BOT_TOKEN=${BOT_TOKEN}
TELEGRAM_ADMIN_ID=${ADMIN_ID}
SERVER_NAME=${SERVER_NAME}
CLOUD_PROVIDER=
DISK_PATH=/host
AGENT_HOST=0.0.0.0
AGENT_PORT=${AGENT_PORT}
AGENT_SECRET=${AGENT_SECRET}
CPU_THRESHOLD=85
RAM_THRESHOLD=85
DISK_THRESHOLD=90
ALERT_INTERVAL_SEC=300
ALERT_COOLDOWN_SEC=1800
WATCHDOG_INTERVAL_SEC=60
SECURITY_ENABLED=true
SECURITY_MAX_ATTEMPTS=5
SECURITY_WINDOW_SEC=300
SECURITY_BAN_DURATION_SEC=86400
SECURITY_CHECK_INTERVAL_SEC=10
SECURITY_ALERT_SSH_LOGIN=true
SECURITY_WHITELIST_IPS=127.0.0.1,::1
GCP_ENABLED=${GCP_ENABLED}
GCP_KEY_PATH=/app/secrets/gcp-key.json
GCP_BILLING_TABLE=${GCP_TABLE}
OCI_ENABLED=${OCI_ENABLED}
OCI_CONFIG_PATH=/app/secrets/oci/config
OCI_TENANCY_OCID=${OCI_TENANCY}
EOF
chmod 600 "${APP_DIR}/.env"

echo "-> Build & jalankan container Docker..."
cd "${APP_DIR}"
${DOCKER_CMD} compose up -d --build

echo ""
echo "========================================================"
echo "  SELESAI! Container tg-monitor (${BOT_MODE}) sudah berjalan."
echo "========================================================"
echo "• Lihat log: ${DOCKER_CMD} logs -f tg-monitor"

if [[ "${BOT_MODE}" == "agent" ]]; then
  PUB_IP="$(curl -fsS --max-time 3 https://api.ipify.org 2>/dev/null || echo 'IP_SERVER_INI')"
  echo ""
  echo "LANGKAH SELANJUTNYA — Daftarkan Agent ini di Bot Telegram Master:"
  echo "  1. Pastikan port ${AGENT_PORT} hanya dibuka untuk IP Master (atau via Tailscale)."
  echo "  2. Di Telegram, tap '🖥 Kelola Server' -> '➕ Tambah Server Baru', lalu kirim:"
  echo ""
  echo "     ${SERVER_NAME} | http://${PUB_IP}:${AGENT_PORT} | ${AGENT_SECRET}"
  echo ""
else
  echo "• Buka Telegram dan kirim /menu atau /start"
  if [[ "${GCP_ENABLED}" == "true" ]]; then
    echo ""
    echo "PENTING (GCP Billing):"
    echo "  Simpan JSON key ke: ${APP_DIR}/secrets/gcp-key.json"
    echo "  Lalu: chmod 600 ${APP_DIR}/secrets/gcp-key.json && ${DOCKER_CMD} compose -f ${APP_DIR}/docker-compose.yml restart"
  fi
  if [[ "${OCI_ENABLED}" == "true" ]]; then
    echo ""
    echo "PENTING (OCI Billing):"
    echo "  Simpan config ke: ${APP_DIR}/secrets/oci/config (key_file=/app/secrets/oci/oci_api_key.pem)"
    echo "  Simpan private key ke: ${APP_DIR}/secrets/oci/oci_api_key.pem"
    echo "  Lalu: chmod 600 ${APP_DIR}/secrets/oci/* && ${DOCKER_CMD} compose -f ${APP_DIR}/docker-compose.yml restart"
  fi
fi
