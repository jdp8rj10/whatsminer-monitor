#!/usr/bin/env bash
# Whatsminer Monitor - server installer (Ubuntu / Debian)
# One-line install:
#   curl -fsSL https://raw.githubusercontent.com/jdp8rj10/whatsminer-monitor/main/install.sh | sudo bash
set -euo pipefail

echo "=== Whatsminer Monitor Installer ==="

if [ "$(id -u)" -ne 0 ]; then
  echo "Run as root: sudo bash install.sh"
  exit 1
fi

REPO_TARBALL="https://github.com/jdp8rj10/whatsminer-monitor/archive/refs/heads/main.tar.gz"
SRC_DIR=""
TMP_DIR=""

cleanup() {
  if [ -n "$TMP_DIR" ] && [ -d "$TMP_DIR" ]; then
    rm -rf "$TMP_DIR"
  fi
}
trap cleanup EXIT

# If the script is piped (curl | sudo bash), download the project first.
if [ -f "./server/app.py" ] && [ -f "./server/manage.sh" ]; then
  SRC_DIR="$(pwd)"
else
  echo
  echo "Downloading project files..."
  TMP_DIR="$(mktemp -d)"
  TAR_FILE="$TMP_DIR/repo.tar.gz"
  if ! command -v curl >/dev/null 2>&1 && ! command -v wget >/dev/null 2>&1; then
    apt-get update -qq
    DEBIAN_FRONTEND=noninteractive apt-get install -y curl ca-certificates >/dev/null
  fi
  if command -v curl >/dev/null 2>&1; then
    curl -fsSL "$REPO_TARBALL" -o "$TAR_FILE"
  else
    wget -qO "$TAR_FILE" "$REPO_TARBALL"
  fi
  tar -xzf "$TAR_FILE" -C "$TMP_DIR"
  SRC_DIR="$(find "$TMP_DIR" -maxdepth 1 -type d -name 'whatsminer-monitor-*' | head -n 1)"
  if [ -z "$SRC_DIR" ] || [ ! -f "$SRC_DIR/server/app.py" ]; then
    echo "Download failed. Check the internet connection and try again."
    exit 1
  fi
fi

# Read from the terminal even when the script is piped (curl | sudo bash).
read_tty() {
  local prompt="$1" __var="$2" input=""
  if [ -r /dev/tty ]; then
    IFS= read -rp "$prompt" input </dev/tty || true
  else
    IFS= read -rp "$prompt" input || true
  fi
  printf -v "$__var" '%s' "$input"
}

gen_pass() {
  head -c 16 /dev/urandom | od -An -tx1 | tr -d ' \n' | cut -c1-12
}

gen_token() {
  head -c 24 /dev/urandom | od -An -tx1 | tr -d ' \n'
}

echo
echo "Installing packages..."
apt-get update -qq
DEBIAN_FRONTEND=noninteractive apt-get install -y \
  python3 python3-flask python3-requests python3-werkzeug \
  python3-venv python3-pip openssl ca-certificates curl >/dev/null

APP_DIR="/opt/miner-monitor"
mkdir -p "$APP_DIR"
cp -r "$SRC_DIR/server/"* "$APP_DIR"/
rm -rf "$APP_DIR/__pycache__"
chmod +x "$APP_DIR/manage.sh"

# Prefer system Python packages. If Flask is missing, fall back to a venv.
PYTHON_BIN="/usr/bin/python3"
if ! "$PYTHON_BIN" -c 'import flask, requests, werkzeug' >/dev/null 2>&1; then
  echo "System Python packages not found, creating a virtual environment..."
  "$PYTHON_BIN" -m venv "$APP_DIR/venv"
  "$APP_DIR/venv/bin/pip" install --quiet --upgrade pip
  "$APP_DIR/venv/bin/pip" install --quiet flask requests werkzeug
  PYTHON_BIN="$APP_DIR/venv/bin/python"
fi

hash_pass() {
  "$PYTHON_BIN" -c 'import sys; from werkzeug.security import generate_password_hash; print(generate_password_hash(sys.argv[1], method="pbkdf2:sha256"))' "$1"
}

echo
echo "--- Panel login ---"
read_tty "Panel username [admin]: " PANEL_USER
PANEL_USER=${PANEL_USER:-admin}

AUTO_PASS="$(gen_pass)"
echo "Press Enter to accept the generated panel password."
read_tty "Panel password [${AUTO_PASS}]: " PANEL_PASS
PANEL_PASS=${PANEL_PASS:-$AUTO_PASS}

echo
echo "--- Miner and server ---"
read_tty "Miner admin password [admin]: " MINER_PASS
MINER_PASS=${MINER_PASS:-admin}
read_tty "Panel port [2727]: " PORT
PORT=${PORT:-2727}
case "$PORT" in
  ''|*[!0-9]*) echo "Invalid port: $PORT"; exit 1 ;;
esac

echo
echo "--- Telegram (optional) ---"
read_tty "Telegram bot token [empty = skip]: " TG_TOKEN
read_tty "Telegram chat id [empty = skip]: " TG_CHAT

echo
# Ask for an existing ESP token (optional). Press Enter to generate a new one.
read_tty "ESP token [empty = new]: " ESP_TOKEN_INPUT

echo "Finishing installation..."
PASS_HASH="$(hash_pass "$PANEL_PASS")"
if [ -n "${ESP_TOKEN_INPUT:-}" ]; then
  ESP_TOKEN_VAL="$ESP_TOKEN_INPUT"
else
  ESP_TOKEN_VAL="$(gen_token)"
fi

mkdir -p /var/lib/miner-monitor
chmod 700 /var/lib/miner-monitor
printf '%s\n' "$ESP_TOKEN_VAL" > /var/lib/miner-monitor/esp_token
chmod 600 /var/lib/miner-monitor/esp_token

cat > /etc/miner-monitor.env <<EOF
PANEL_USER=${PANEL_USER}
PANEL_PASSWORD_HASH=${PASS_HASH}
TELEGRAM_BOT_TOKEN=${TG_TOKEN}
TELEGRAM_CHAT_ID=${TG_CHAT}
SVIX_API_KEY=
MINER_PASSWORD=${MINER_PASS}
MINER_PORT=${PORT}
MINER_DATA_DIR=/var/lib/miner-monitor
ESP_TOKEN=${ESP_TOKEN_VAL}
EOF
chmod 600 /etc/miner-monitor.env

cp "$APP_DIR/manage.sh" /usr/local/bin/miner-monitor
chmod +x /usr/local/bin/miner-monitor

cat > /etc/systemd/system/miner-monitor.service <<EOF
[Unit]
Description=Whatsminer Monitor Server
After=network.target

[Service]
EnvironmentFile=/etc/miner-monitor.env
WorkingDirectory=${APP_DIR}
ExecStart=${PYTHON_BIN} ${APP_DIR}/app.py
Restart=always
RestartSec=5

[Install]
WantedBy=multi-user.target
EOF

systemctl daemon-reload
systemctl enable --now miner-monitor.service
systemctl restart miner-monitor.service

# Open the panel port if the local firewall is active.
if command -v ufw >/dev/null 2>&1 && ufw status 2>/dev/null | grep -q "Status: active"; then
  ufw allow "${PORT}/tcp" >/dev/null 2>&1 || true
fi

IP="$(hostname -I 2>/dev/null | awk '{print $1}')"
echo
echo "=== Installed ==="
echo "Panel     : http://${IP:-SERVER_IP}:${PORT}/m1191/"
echo "User      : ${PANEL_USER}"
echo "Pass      : ${PANEL_PASS}"
echo "ESP token : ${ESP_TOKEN_VAL}"
echo "Menu      : sudo miner-monitor"
echo "Config    : /etc/miner-monitor.env"
echo
echo "Next step (ESP8266): put the ESP token above into"
echo "  esp8266/miner_monitor.ino -> const char* ESP_TOKEN = \"...\";"
echo "If the panel does not open, allow TCP port ${PORT} in your VPS firewall."
