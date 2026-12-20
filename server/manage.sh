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
    echo "این منو را با root یا sudo اجرا کن."
    exit 1
  fi
}

restart_service() {
  if systemctl restart "$SERVICE"; then
    echo "سرویس ری‌استارت شد."
  else
    echo "ری‌استارت سرویس ناموفق بود."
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
  echo "--- وضعیت ---"
  systemctl --no-pager --full status "$SERVICE" 2>/dev/null | head -n 12 || true
}

show_logs() {
  journalctl -u "$SERVICE" -n 60 --no-pager 2>/dev/null || true
}

show_login() {
  local user pass_txt="(به‌صورت هش ذخیره شده — برای تغییر، گزینه ۵)" token
  user="$(get_env PANEL_USER)"
  user="${user:-admin}"
  if [ -z "$(get_env PANEL_PASSWORD_HASH)" ] && [ -n "$(get_env PANEL_PASSWORD)" ]; then
    pass_txt="$(get_env PANEL_PASSWORD)"
  fi
  token="$(get_env ESP_TOKEN)"
  if [ -z "$token" ] && [ -f "$DATA_DIR/esp_token" ]; then
    token="$(cat "$DATA_DIR/esp_token" 2>/dev/null || true)"
  fi
  echo "آدرس پنل : $(panel_url)"
  echo "یوزر پنل : $user"
  echo "رمز پنل  : $pass_txt"
  echo "رمز ماینر: $(get_env MINER_PASSWORD)"
  echo "پورت     : $(get_env MINER_PORT)"
  echo "توکن ESP : ${token:-(تنظیم نشده)}"
  echo "فایل تنظیمات: $ENV_FILE"
}

change_username() {
  local cur new
  cur="$(get_env PANEL_USER)"
  cur="${cur:-admin}"
  ask "یوزر پنل [$cur]: " "$cur" new
  set_env PANEL_USER "$new"
  restart_service
  echo "یوزر پنل شد: $new"
  echo "ورودهای قبلی باطل شدند و باید دوباره وارد شوی."
}

change_panel_password() {
  local auto new
  auto="$(gen_pass)"
  echo "رمز جدید را بزن، یا فقط Enter بزن تا خودکار ساخته شود."
  ask "رمز پنل [$auto]: " "$auto" new
  set_env PANEL_PASSWORD_HASH "$(hash_pass "$new")"
  remove_env PANEL_PASSWORD
  restart_service
  echo "رمز پنل شد: $new"
  echo "این رمز فقط همین یک بار نمایش داده می‌شود. ورودهای قبلی باطل شدند."
}

change_miner_password() {
  local cur new
  cur="$(get_env MINER_PASSWORD)"
  cur="${cur:-admin}"
  ask "رمز ادمین ماینرها [$cur]: " "$cur" new
  set_env MINER_PASSWORD "$new"
  restart_service
  echo "رمز ماینرها شد: $new"
}

change_port() {
  local cur new
  cur="$(get_env MINER_PORT)"
  cur="${cur:-2727}"
  ask "پورت پنل [$cur]: " "$cur" new
  set_env MINER_PORT "$new"
  restart_service
  echo "پورت شد: $new"
  echo "آدرس جدید: $(panel_url)"
}

set_telegram() {
  local cur_t new_t new_c
  cur_t="$(get_env TELEGRAM_BOT_TOKEN)"
  if [ -n "$cur_t" ]; then
    echo "توکن فعلی: $cur_t"
  else
    echo "تلگرام خالی است. برای خاموش کردن، Enter بزن."
  fi
  # allow empty input to keep current value
  if [ -r /dev/tty ]; then
    IFS= read -rp "توکن ربات تلگرام [خالی = بدون تغییر]: " new_t </dev/tty || true
    IFS= read -rp "چت‌آیدی تلگرام [خالی = بدون تغییر]: " new_c </dev/tty || true
  else
    IFS= read -rp "توکن ربات تلگرام [خالی = بدون تغییر]: " new_t || true
    IFS= read -rp "چت‌آیدی تلگرام [خالی = بدون تغییر]: " new_c || true
  fi
  [ -n "$new_t" ] && set_env TELEGRAM_BOT_TOKEN "$new_t"
  [ -n "$new_c" ] && set_env TELEGRAM_CHAT_ID "$new_c"
  restart_service
  echo "تنظیمات تلگرام ذخیره شد."
}

do_uninstall() {
  if [ "${1:-}" != "--yes" ]; then
    confirm "نصب کامل حذف شود؟" || return 0
  fi
  systemctl disable --now "$SERVICE" 2>/dev/null || true
  rm -f "/etc/systemd/system/$SERVICE"
  systemctl daemon-reload 2>/dev/null || true
  rm -rf "$APP_DIR"
  rm -f "$ENV_FILE"
  rm -f "$BIN_PATH"
  if confirm "داده‌های ذخیره‌شده (data.json) هم حذف شود؟"; then
    rm -rf "$DATA_DIR"
    echo "داده‌ها هم حذف شد."
  else
    echo "داده‌ها در $DATA_DIR باقی ماند."
  fi
  echo "نصب حذف شد."
  exit 0
}

menu() {
  while true; do
    echo
    echo "===== Whatsminer Monitor - منوی مدیریت ====="
    echo "1) وضعیت سرویس"
    echo "2) ری‌استارت سرویس"
    echo "3) لاگ‌ها (۶۰ خط آخر)"
    echo "4) تغییر یوزر پنل"
    echo "5) تغییر رمز پنل (خودکار با Enter)"
    echo "6) تغییر رمز ادمین ماینرها"
    echo "7) تغییر پورت پنل"
    echo "8) تنظیم تلگرام"
    echo "9) نمایش آدرس و اطلاعات ورود پنل (و توکن ESP)"
    echo "10) نمایش توکن ESP"
    echo "11) لغو نصب"
    echo "0) خروج"
    local choice=""
    if [ -r /dev/tty ]; then
      IFS= read -rp "انتخاب: " choice </dev/tty || exit 0
    else
      IFS= read -rp "انتخاب: " choice || exit 0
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
      10) show_login | grep '^توکن ESP' || true ;;
      11) do_uninstall ;;
      0|q|exit) exit 0 ;;
      *) echo "گزینه نامعتبر." ;;
    esac
  done
}

require_root

case "${1:-}" in
  status) show_status ;;
  logs) show_logs ;;
  restart) restart_service ;;
  info) show_login ;;
  passwd) change_panel_password ;;
  uninstall)
    if [ "${2:-}" = "--yes" ]; then do_uninstall --yes; else do_uninstall; fi
    ;;
  ""|menu) menu ;;
  *) echo "Use: miner-monitor [status|logs|restart|info|passwd|uninstall]" ;;
esac
