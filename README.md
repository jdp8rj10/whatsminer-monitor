# Whatsminer Monitor (ESP8266 + Ubuntu VPS)

ESP8266 polls Whatsminer miners (old/new firmware) every 10s and posts to an Ubuntu server. Server stores data, shows a web panel at `/m1191/`, and can send Telegram alerts.

## Structure
- `esp8266/` Arduino sketch
- `server/` Flask app + web panel
- `docs/` install & API docs (EN/FA)
- `install.sh` one-line server installer

## Quick start
See `docs/INSTALL.md` and `docs/INSTALL.fa.md`.