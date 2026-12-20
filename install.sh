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
  "$APP_DIR/venv/bin/pip" install --quiet -r "$APP_DIR/requirements.txt"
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
echo "--- SSL certificate (optional) ---"
echo "1) IP address (Let's Encrypt, public IP only)"
echo "2) Domain name"
echo "3) Skip"
read_tty "Choose [3]: " SSL_CHOICE
SSL_CHOICE=${SSL_CHOICE:-3}

SSL_ENABLED="0"
SSL_CERT_PATH=""
SSL_KEY_PATH=""
SSL_IDENT=""
SSL_EMAIL=""
PANEL_COOKIE_SECURE="0"

case "$SSL_CHOICE" in
  1|2)
    read_tty "Email for Let's Encrypt (optional): " SSL_EMAIL
    if [ "$SSL_CHOICE" = "1" ]; then
      PUB_IP=""
      if command -v curl >/dev/null 2>&1; then
        PUB_IP="$(curl -fsSL --max-time 10 https://api.ipify.org 2>/dev/null || curl -fsSL --max-time 10 https://ifconfig.me 2>/dev/null || true)"
      fi
      if [ -z "$PUB_IP" ]; then
        read_tty "Public IP address: " PUB_IP
      else
        echo "Detected public IP: $PUB_IP"
        read_tty "Use this IP? [Y/n]: " _ans
        case "$_ans" in n|N|no|NO) read_tty "Public IP address: " PUB_IP ;; esac
      fi
      SSL_IDENT="$PUB_IP"
    else
      read_tty "Domain name: " SSL_IDENT
    fi
    if [ -n "$SSL_IDENT" ]; then
      echo "Installing acme.sh..."
      if [ ! -x /root/.acme.sh/acme.sh ]; then
        if [ -n "$SSL_EMAIL" ]; then
          curl -fsSL https://get.acme.sh | sh -s email="$SSL_EMAIL" >/dev/null 2>&1 || true
        else
          curl -fsSL https://get.acme.sh | sh >/dev/null 2>&1 || true
        fi
      fi
      if [ -x /root/.acme.sh/acme.sh ]; then
        mkdir -p /etc/miner-monitor/ssl
        echo "Issuing certificate for $SSL_IDENT ..."
        if [ "$SSL_CHOICE" = "1" ]; then
                      ISSUE_CMD=(/root/.acme.sh/acme.sh --issue --server letsencrypt -d "$SSL_IDENT" --standalone --certificate-profile shortlived --days 5 -k 2048)
        else
                      ISSUE_CMD=(/root/.acme.sh/acme.sh --issue -d "$SSL_IDENT" --standalone -k 2048)
        fi
        if "${ISSUE_CMD[@]}" >/tmp/acme_issue.log 2>&1; then
          /root/.acme.sh/acme.sh --install-cert -d "$SSL_IDENT"             --fullchain-file /etc/miner-monitor/ssl/fullchain.pem             --key-file /etc/miner-monitor/ssl/privkey.pem             --reloadcmd "systemctl restart miner-monitor.service" >/tmp/acme_install.log 2>&1 || true
          if [ -f /etc/miner-monitor/ssl/fullchain.pem ] && [ -f /etc/miner-monitor/ssl/privkey.pem ]; then
            SSL_ENABLED="1"
            SSL_CERT_PATH="/etc/miner-monitor/ssl/fullchain.pem"
            SSL_KEY_PATH="/etc/miner-monitor/ssl/privkey.pem"
            PANEL_COOKIE_SECURE="1"
            echo "SSL certificate issued successfully."
            # Auto-renewal cron
            if [ "$SSL_CHOICE" = "1" ]; then
              cat > /etc/cron.d/miner-monitor-ssl <<EOF
# Auto-renew SSL certificate for miner-monitor (IP, every 5 days)
0 3 */5 * * root /root/.acme.sh/acme.sh --renew -d $SSL_IDENT --force >/dev/null 2>&1 && systemctl restart miner-monitor.service
EOF
            else
              cat > /etc/cron.d/miner-monitor-ssl <<EOF
# Auto-renew SSL certificate for miner-monitor (domain, every 30 days)
0 3 1,31 * * root /root/.acme.sh/acme.sh --renew -d $SSL_IDENT --force >/dev/null 2>&1 && systemctl restart miner-monitor.service
EOF
            fi
            chmod 644 /etc/cron.d/miner-monitor-ssl
          else
            echo "Certificate install failed. See /tmp/acme_install.log"
          fi
        else
          echo "Certificate issuance failed. See /tmp/acme_issue.log"
          tail -n 20 /tmp/acme_issue.log
        fi
      else
        echo "acme.sh installation failed; skipping SSL."
      fi
    fi
    ;;
esac

echo
echo "Finishing installation..."
PASS_HASH="$(hash_pass "$PANEL_PASS")"
ESP_TOKEN_VAL="$(gen_token)"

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
ESP_WIFI_SSID=YOUR_WIFI_NAME
ESP_WIFI_PASS=YOUR_WIFI_PASSWORD
SSL_CERT=${SSL_CERT_PATH}
SSL_KEY=${SSL_KEY_PATH}
SSL_IDENT=${SSL_IDENT}
PANEL_COOKIE_SECURE=${PANEL_COOKIE_SECURE}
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
  if [ "${SSL_ENABLED}" = "1" ]; then
    ufw allow "80/tcp" >/dev/null 2>&1 || true
  fi
fi

IP="$(hostname -I 2>/dev/null | awk '{print $1}')"
echo
echo "=== Installed ==="
if [ "${SSL_ENABLED}" = "1" ]; then
  echo "Panel     : https://${IP:-SERVER_IP}:${PORT}/m1191/"
else
  echo "Panel     : http://${IP:-SERVER_IP}:${PORT}/m1191/"
fi
echo "User      : ${PANEL_USER}"
echo "Pass      : ${PANEL_PASS}"
echo "ESP token : ${ESP_TOKEN_VAL}"
if [ "${SSL_ENABLED}" = "1" ]; then
  echo "SSL       : enabled for ${SSL_IDENT}"
fi
echo "Menu      : sudo miner-monitor"
echo "Config    : /etc/miner-monitor.env"
echo
echo "Next step (ESP8266): put the ESP token above into"
echo "  esp8266/miner_monitor.ino -> const char* ESP_TOKEN = \"...\";"
echo "If the panel does not open, allow TCP port ${PORT} in your VPS firewall."
