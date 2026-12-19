#!/usr/bin/env bash
set -euo pipefail

echo "=== Whatsminer Monitor Installer ==="

if [ "$(id -u)" -ne 0 ]; then
  echo "Run as root (sudo)."
  exit 1
fi

read -rp "Telegram bot token (leave empty to skip): " TG_TOKEN
read -rp "Telegram chat id (leave empty to skip): " TG_CHAT
read -rp "Server port [2727]: " PORT
PORT=${PORT:-2727}

apt-get update -qq
DEBIAN_FRONTEND=noninteractive apt-get install -y python3 python3-flask python3-requests git >/dev/null

APP_DIR="/opt/miner-monitor"
mkdir -p "$APP_DIR"
# If running from a cloned repo, copy files; otherwise expect manual placement
if [ -f "./server/app.py" ]; then
  cp -r ./server/* "$APP_DIR"/
  cp -r ./docs "$APP_DIR"/ 2>/dev/null || true
fi

mkdir -p /var/lib/miner-monitor
cat > /etc/miner-monitor.env <<EOF
TELEGRAM_BOT_TOKEN=${TG_TOKEN}
TELEGRAM_CHAT_ID=${TG_CHAT}
MINER_PORT=${PORT}
MINER_DATA_DIR=/var/lib/miner-monitor
EOF

cat > /etc/systemd/system/miner-monitor.service <<EOF
[Unit]
Description=Whatsminer Monitor Server
After=network.target

[Service]
EnvironmentFile=/etc/miner-monitor.env
WorkingDirectory=${APP_DIR}
ExecStart=/usr/bin/python3 ${APP_DIR}/app.py
Restart=always
RestartSec=5

[Install]
WantedBy=multi-user.target
EOF

systemctl daemon-reload
systemctl enable --now miner-monitor.service

echo "Installed. Panel: http://$(hostname -I | awk '{print $1}'):${PORT}/m1191/"
echo "Edit config: /etc/miner-monitor.env"