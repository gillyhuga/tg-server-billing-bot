#!/usr/bin/env bash
set -euo pipefail

APP_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
SERVICE_NAME="tg-monitor"

echo "-> Menarik update terbaru dari Git..."
git -C "${APP_DIR}" pull --ff-only

echo "-> Memperbarui library Python..."
"${APP_DIR}/venv/bin/pip" install -q -r "${APP_DIR}/requirements.txt"

echo "-> Restart service ${SERVICE_NAME}..."
sudo systemctl restart "${SERVICE_NAME}"
sudo systemctl status "${SERVICE_NAME}" --no-pager -l
