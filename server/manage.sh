#!/usr/bin/env bash
# Whatsminer Monitor - server management menu
set -u

ENV_FILE="/etc/miner-monitor.env"
SERVICE="miner-monitor.service"
APP_DIR="/opt/miner-monitor"
BIN_PATH="/usr/local/bin/miner-monitor"
DATA_DIR="/var/lib/miner-monitor"

gen_pass() {
  head -c 16 /dev/urandom | od -An -tx1 | tr -d ' \n' | cut -c1-12
}

hash_pass() {
  local py="python3"
  [ -x "$APP_DIR/venv/bin/python" ] && py="$APP_DIR/venv/bin/python"
  "$py" -c 'import sys; from werkzeug.security import generate_password_hash; print(generate_password_hash(sys.argv[1], method="pbkdf2:sha256"))' "$1"
}

get_env() {
  local key="$1"
  [ -f "$ENV_FILE" ] || return 0
  grep -E "^${key}=" "$ENV_FILE" 2>/dev/null | tail -n 1 | cut -d= -f2-
}

set_env() {
  local key="$1" val="$2" tmp
  touch "$ENV_FILE"
  tmp="$(mktemp)"
  grep -v -E "^${key}=" "$ENV_FILE" > "$tmp" || true
  printf '%s=%s\n' "$key" "$val" >> "$tmp"
  cat "$tmp" > "$ENV_FILE"
  rm -f "$tmp"
  chmod 600 "$ENV_FILE"
}

remove_env() {
  local key="$1" tmp
  [ -f "$ENV_FILE" ] || return 0
  tmp="$(mktemp)"
  grep -v -E "^${key}=" "$ENV_FILE" > "$tmp" || true
  cat "$tmp" > "$ENV_FILE"
  rm -f "$tmp"
}

ask() {
  local prompt="$1" default="$2" __var="$3" input=""
  if [ -r /dev/tty ]; then
    IFS= read -rp "$prompt" input </dev/tty || true
  else
    IFS= read -rp "$prompt" input || true
  fi
  [ -n "$input" ] || input="$default"
  printf -v "$__var" '%s' "$input"
}

confirm() {
  local prompt="$1" ans=""
  if [ -r /dev/tty ]; then
    IFS= read -rp "$prompt [y/N]: " ans </dev/tty || true
  else
    IFS= read -rp "$prompt [y/N]: " ans || true
  fi
  case "$ans" in y|Y|yes|YES) return 0 ;; *) return 1 ;; esac
}

require_root() {
  if [ "$(id -u)" -ne 0 ]; then
    echo "Run this menu as root or with sudo."
    exit 1
  fi
}

restart_service() {
  if systemctl restart "$SERVICE"; then
    echo "Service restarted."
  else
    echo "Service restart failed."
  fi
}

panel_url() {
  local port ip
  port="$(get_env MINER_PORT)"
  port="${port:-2727}"
  ip="$(hostname -I 2>/dev/null | awk '{print $1}')"
  echo "http://${ip:-SERVER_IP}:${port}/m1191/"
}

show_status() {
  echo "--- Status ---"
  systemctl --no-pager --full status "$SERVICE" 2>/dev/null | head -n 12 || true
}

show_logs() {
  journalctl -u "$SERVICE" -n 60 --no-pager 2>/dev/null || true
}

show_login() {
  local user pass_txt="(stored as hash - use option 5 to change)" token
  user="$(get_env PANEL_USER)"
  user="${user:-admin}"
  if [ -z "$(get_env PANEL_PASSWORD_HASH)" ] && [ -n "$(get_env PANEL_PASSWORD)" ]; then
    pass_txt="$(get_env PANEL_PASSWORD)"
  fi
  token="$(get_env ESP_TOKEN)"
  if [ -z "$token" ] && [ -f "$DATA_DIR/esp_token" ]; then
    token="$(cat "$DATA_DIR/esp_token" 2>/dev/null || true)"
  fi
  echo "Panel URL  : $(panel_url)"
  echo "Panel user : $user"
  echo "Panel pass : $pass_txt"
  echo "Miner pass : $(get_env MINER_PASSWORD)"
  echo "Port       : $(get_env MINER_PORT)"
  echo "ESP token  : ${token:-(not set)}"
  echo "Config file: $ENV_FILE"
}

change_username() {
  local cur new
  cur="$(get_env PANEL_USER)"
  cur="${cur:-admin}"
  ask "Panel username [$cur]: " "$cur" new
  set_env PANEL_USER "$new"
  restart_service
  echo "Panel username set to: $new"
  echo "Previous sessions are invalid; log in again."
}

change_panel_password() {
  local auto new
  auto="$(gen_pass)"
  echo "Enter a new password, or press Enter to generate one."
  ask "Panel password [$auto]: " "$auto" new
  set_env PANEL_PASSWORD_HASH "$(hash_pass "$new")"
  remove_env PANEL_PASSWORD
  restart_service
  echo "Panel password set to: $new"
  echo "This password is shown only once. Previous sessions are invalid."
}

change_miner_password() {
  local cur new
  cur="$(get_env MINER_PASSWORD)"
  cur="${cur:-admin}"
  ask "Miner admin password [$cur]: " "$cur" new
  set_env MINER_PASSWORD "$new"
  restart_service
  echo "Miner password set to: $new"
}

change_port() {
  local cur new
  cur="$(get_env MINER_PORT)"
  cur="${cur:-2727}"
  ask "Panel port [$cur]: " "$cur" new
  set_env MINER_PORT "$new"
  restart_service
  echo "Port set to: $new"
  echo "New URL: $(panel_url)"
}

set_telegram() {
  local cur_t new_t new_c
  cur_t="$(get_env TELEGRAM_BOT_TOKEN)"
  if [ -n "$cur_t" ]; then
    echo "Current token: $cur_t"
  else
    echo "Telegram is empty. Press Enter to keep it disabled."
  fi
  if [ -r /dev/tty ]; then
    IFS= read -rp "Telegram bot token [empty = no change]: " new_t </dev/tty || true
    IFS= read -rp "Telegram chat id [empty = no change]: " new_c </dev/tty || true
  else
    IFS= read -rp "Telegram bot token [empty = no change]: " new_t || true
    IFS= read -rp "Telegram chat id [empty = no change]: " new_c || true
  fi
  [ -n "$new_t" ] && set_env TELEGRAM_BOT_TOKEN "$new_t"
  [ -n "$new_c" ] && set_env TELEGRAM_CHAT_ID "$new_c"
  restart_service
  echo "Telegram settings saved."
}

do_uninstall() {
  if [ "${1:-}" != "--yes" ]; then
    confirm "Remove the full installation?" || return 0
  fi
  systemctl disable --now "$SERVICE" 2>/dev/null || true
  rm -f "/etc/systemd/system/$SERVICE"
  systemctl daemon-reload 2>/dev/null || true
  rm -rf "$APP_DIR"
  rm -f "$ENV_FILE"
  rm -f "$BIN_PATH"
  if confirm "Delete saved data (data.json) too?"; then
    rm -rf "$DATA_DIR"
    echo "Data deleted."
  else
    echo "Data kept in $DATA_DIR."
  fi
  echo "Uninstall complete."
  exit 0
}

menu() {
  while true; do
    echo
    echo "===== Whatsminer Monitor - Management Menu ====="
    echo "1) Service status"
    echo "2) Restart service"
    echo "3) Logs (last 60 lines)"
    echo "4) Change panel username"
    echo "5) Change panel password (auto with Enter)"
    echo "6) Change miner admin password"
    echo "7) Change panel port"
    echo "8) Telegram settings"
    echo "9) Show panel URL and login info (and ESP token)"
    echo "10) Show ESP token"
    echo "11) Uninstall"
    echo "0) Exit"
    local choice=""
    if [ -r /dev/tty ]; then
      IFS= read -rp "Choice: " choice </dev/tty || exit 0
    else
      IFS= read -rp "Choice: " choice || exit 0
    fi
    case "$choice" in
      1) show_status ;;
      2) restart_service ;;
      3) show_logs ;;
      4) change_username ;;
      5) change_panel_password ;;
      6) change_miner_password ;;
      7) change_port ;;
      8) set_telegram ;;
      9) show_login ;;
      10) show_login | grep '^ESP token' || true ;;
      11) do_uninstall ;;
      0|q|exit) exit 0 ;;
      *) echo "Invalid option." ;;
    esac
  done
}

require_root

# CLI argument handling
case "${1:-}" in
  status) show_status ;;
  logs) show_logs ;;
  restart) restart_service ;;
  info) show_login ;;
  passwd) change_panel_password ;;
  username)
    if [ -n "${2:-}" ]; then set_env PANEL_USER "$2"; restart_service; echo "Panel username set to: $2"; else change_username; fi
    ;;
  miner_password)
    if [ -n "${2:-}" ]; then set_env MINER_PASSWORD "$2"; restart_service; echo "Miner password set to: $2"; else change_miner_password; fi
    ;;
  port)
    if [ -n "${2:-}" ]; then set_env MINER_PORT "$2"; restart_service; echo "Port set to: $2"; else change_port; fi
    ;;
  esp_token)
    show_login | grep '^ESP token' || true
    ;;
  uninstall)
    if [ "${2:-}" = "--yes" ]; then do_uninstall --yes; else do_uninstall; fi
    ;;
  ""|menu) menu ;;
  *) echo "Use: miner-monitor [status|logs|restart|info|passwd|username|miner_password|port|esp_token|uninstall]" ;;
esac