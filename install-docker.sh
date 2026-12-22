#!/usr/bin/env bash
set -euo pipefail

APP_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"

echo "========================================================"
echo "  Installer Docker — Bot Telegram Monitor & Billing"
echo "========================================================"
echo "Lokasi instalasi: ${APP_DIR}"
echo ""

# Pastikan Docker tersedia
if ! command -v docker >/dev/null 2>&1; then
  echo "-> Docker belum terpasang. Menginstall Docker..."
  curl -fsSL https://get.docker.com | sudo sh
  sudo usermod -aG docker "${USER}" || true
fi

# Gunakan sudo jika user belum masuk grup docker di sesi saat ini
DOCKER_CMD="docker"
if ! docker info >/dev/null 2>&1; then
  DOCKER_CMD="sudo docker"
fi

read -rp "1. Masukkan TELEGRAM_BOT_TOKEN: " BOT_TOKEN </dev/tty
read -rp "2. Masukkan TELEGRAM_ADMIN_ID (angka): " ADMIN_ID </dev/tty
read -rp "3. Nama Server [GCP-e2-micro-Iowa]: " SERVER_NAME </dev/tty
SERVER_NAME=${SERVER_NAME:-GCP-e2-micro-Iowa}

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

mkdir -p "${APP_DIR}/secrets/oci"
chmod 700 "${APP_DIR}/secrets" "${APP_DIR}/secrets/oci"

echo ""
echo "-> Menulis file konfigurasi ${APP_DIR}/.env..."
cat << EOF > "${APP_DIR}/.env"
TELEGRAM_BOT_TOKEN=${BOT_TOKEN}
TELEGRAM_ADMIN_ID=${ADMIN_ID}
SERVER_NAME=${SERVER_NAME}
DISK_PATH=/host
CPU_THRESHOLD=85
RAM_THRESHOLD=85
DISK_THRESHOLD=90
ALERT_INTERVAL_SEC=300
ALERT_COOLDOWN_SEC=1800
SECURITY_ENABLED=true
SECURITY_MAX_ATTEMPTS=5
SECURITY_WINDOW_SEC=300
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
echo "  SELESAI! Container tg-monitor sudah berjalan."
echo "========================================================"
echo "• Cek Telegram dan kirim /start atau /status"
echo "• Lihat log: ${DOCKER_CMD} logs -f tg-monitor"
if [[ "${GCP_ENABLED}" == "true" ]]; then
  echo ""
  echo "PENTING (GCP Billing):"
  echo "  Simpan JSON key Service Account ke: ${APP_DIR}/secrets/gcp-key.json"
  echo "  Lalu jalankan:"
  echo "    chmod 600 ${APP_DIR}/secrets/gcp-key.json && ${DOCKER_CMD} compose -f ${APP_DIR}/docker-compose.yml restart"
fi
if [[ "${OCI_ENABLED}" == "true" ]]; then
  echo ""
  echo "PENTING (OCI Billing):"
  echo "  1. Simpan file config OCI ke: ${APP_DIR}/secrets/oci/config"
  echo "  2. Simpan private key (.pem) ke: ${APP_DIR}/secrets/oci/oci_api_key.pem"
  echo "  3. Di dalam ${APP_DIR}/secrets/oci/config, pastikan baris key_file berisi:"
  echo "       key_file=/app/secrets/oci/oci_api_key.pem"
  echo "  4. Jalankan:"
  echo "       chmod 600 ${APP_DIR}/secrets/oci/* && ${DOCKER_CMD} compose -f ${APP_DIR}/docker-compose.yml restart"
fi
