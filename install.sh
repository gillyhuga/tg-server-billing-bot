#!/usr/bin/env bash
set -euo pipefail

APP_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
SERVICE_NAME="tg-monitor"

echo "========================================================"
echo "  Installer Bot Telegram Monitor Server & Cloud Billing"
echo "========================================================"
echo "Lokasi instalasi: ${APP_DIR}"
echo ""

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
  read -rp "   OCI Tenancy OCID (opsional, Enter jika ikut ~/.oci/config): " OCI_TENANCY </dev/tty
else
  OCI_ENABLED="false"
  OCI_TENANCY=""
fi

echo ""
echo "-> [1/4] Menginstall python3-venv & python3-pip..."
sudo apt-get update -qq
sudo apt-get install -y -qq python3-venv python3-pip

echo "-> [2/4] Menulis file konfigurasi ${APP_DIR}/.env..."
cat << EOF > "${APP_DIR}/.env"
TELEGRAM_BOT_TOKEN=${BOT_TOKEN}
TELEGRAM_ADMIN_ID=${ADMIN_ID}
SERVER_NAME=${SERVER_NAME}
CPU_THRESHOLD=85
RAM_THRESHOLD=85
DISK_THRESHOLD=90
ALERT_INTERVAL_SEC=300
ALERT_COOLDOWN_SEC=1800
GCP_ENABLED=${GCP_ENABLED}
GCP_KEY_PATH=${APP_DIR}/gcp-key.json
GCP_BILLING_TABLE=${GCP_TABLE}
OCI_ENABLED=${OCI_ENABLED}
OCI_CONFIG_PATH=${HOME}/.oci/config
OCI_TENANCY_OCID=${OCI_TENANCY}
EOF
chmod 600 "${APP_DIR}/.env"

echo "-> [3/4] Membuat virtualenv & install library Python..."
python3 -m venv "${APP_DIR}/venv"
"${APP_DIR}/venv/bin/pip" install -q --upgrade pip
"${APP_DIR}/venv/bin/pip" install -q -r "${APP_DIR}/requirements.txt"

echo "-> [4/4] Memasang & menjalankan service systemd (${SERVICE_NAME})..."
sudo tee "/etc/systemd/system/${SERVICE_NAME}.service" > /dev/null << EOF
[Unit]
Description=Telegram Server & Cloud Billing Monitor Bot
After=network-online.target
Wants=network-online.target

[Service]
Type=simple
User=${USER}
WorkingDirectory=${APP_DIR}
ExecStart=${APP_DIR}/venv/bin/python ${APP_DIR}/bot.py
Restart=always
RestartSec=10

[Install]
WantedBy=multi-user.target
EOF

sudo systemctl daemon-reload
sudo systemctl enable --now "${SERVICE_NAME}"

echo ""
echo "========================================================"
echo "  SELESAI! Bot sudah aktif di background."
echo "========================================================"
echo "• Cek Telegram dan kirim /start atau /status"
echo "• Lihat log: sudo journalctl -u ${SERVICE_NAME} -f"
if [[ "${GCP_ENABLED}" == "true" ]]; then
  echo ""
  echo "PENTING (GCP Billing):"
  echo "  Simpan JSON key Service Account ke: ${APP_DIR}/gcp-key.json"
  echo "  Lalu jalankan:"
  echo "    chmod 600 ${APP_DIR}/gcp-key.json && sudo systemctl restart ${SERVICE_NAME}"
fi
if [[ "${OCI_ENABLED}" == "true" ]]; then
  echo ""
  echo "PENTING (OCI Billing):"
  echo "  Simpan config OCI di ${HOME}/.oci/config dan private key (.pem), lalu restart:"
  echo "    sudo systemctl restart ${SERVICE_NAME}"
fi
