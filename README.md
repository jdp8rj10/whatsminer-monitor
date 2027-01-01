# Whatsminer Monitor

An ESP8266 + Ubuntu VPS monitoring panel for Whatsminer ASIC miners.

- The ESP8266 scans its local `/24` subnet, finds Whatsminer miners, reads them
  through the old API (port 4028) or the new API (port 4433), and posts the data
  to your server every 10 seconds.
- The server stores the data, serves a modern RTL Persian web panel with login,
  and can send Telegram alerts.
- You can manage miners from the panel: restart, reboot, power off/on, change
  pools, and see a log of resets and manual actions.

Persian README: [README.fa.md](README.fa.md)

## Features

- Automatic miner discovery on the ESP's subnet (no miner IP list to edit).
- Supports old and new Whatsminer firmware APIs.
- Panel at a secret path (`/m1191/`) with username/password login, CSRF
  protection, lockout after failed logins, and a 30-day session.
- Unknown paths such as `/` return `404`, so the panel path is not revealed.
- Separate ESP8266 card: online state, WiFi signal, free memory, uptime, IP,
  chip info, DHT11 temperature/humidity (optional sensor on D4).
- Manual "refresh now" button: the server sends a command to the ESP through
  the command channel and the ESP polls all miners immediately.
- Miner reset/reboot event log, with detection of automatic restarts.
- Telegram alerts for zero hashrate, high temperature, high reject rate,
  inactive pools, and miner errors (optional).
- Two-channel 5V relay control from the panel (D5/GPIO14 and D6/GPIO12, active-LOW).
  Each relay change asks for confirmation first (Accept/Reject cards).
- Each miner card shows accepted and rejected share counts from the panel.
- History charts: tap or click a card to open its chart. Ranges: last 30 minutes,
  1 hour, 8 hours, 12 hours, 24 hours, and earlier days. Time step: 1 minute,
  5 minutes (default), 30 minutes, 1 hour, 24 hours. History stays on the server
  for 14 days; the ESP does no chart work.
- Optional outbound webhooks through Svix for miner events.
- Server management menu: `sudo miner-monitor`.

## Requirements

- Ubuntu 20.04 / 22.04 / 24.04 or Debian 11/12 VPS, root access.
- NodeMCU ESP8266 board (ESP-12E) or an ESP32 board with a USB cable.
- Whatsminer miners on the same LAN as the ESP8266.
- Optional: DHT11 temperature/humidity sensor on pin D4 (GPIO2).

The installer installs all server packages by itself (`python3`, Flask, requests,
Werkzeug, OpenSSL). You do not need to install anything on the server before.

## Server installation (one line)

```bash
curl -fsSL https://raw.githubusercontent.com/jdp8rj10/whatsminer-monitor/main/install.sh | sudo bash
```

The installer:

1. Downloads the project (if it is not already in the current folder).
2. Installs the required packages.
3. Asks for the panel username, password (Enter = random password), miner admin
   password, panel port, optional Telegram settings, and an optional ESP token
   (Enter = new token).
4. Writes `/etc/miner-monitor.env` and starts the `miner-monitor` systemd service.
5. Opens the panel port in `ufw` if `ufw` is active.
6. Prints the panel URL, login, and ESP token.

Keep the printed ESP token. You need it for the ESP8266 sketch.

### Install from a cloned folder

```bash
git clone https://github.com/jdp8rj10/whatsminer-monitor.git
cd whatsminer-monitor
sudo bash install.sh
```

### Panel access

- URL: `http://SERVER_IP:2727/m1191/` (port is the one you entered).
- The server root `/` returns `404` on purpose. Only `/m1191/` opens the panel.
- After one correct login, the browser stays logged in for 30 days.

## Server management

```bash
sudo miner-monitor
```

Menu items:
1. Service status
2. Restart service
3. Last 60 log lines
4. Change panel username
5. Change panel password (Enter = random)
6. Change miner admin password
7. Change panel port
8. Set Telegram token and chat id
9. Show panel URL, login details, and ESP token
10. Show ESP token
11. Uninstall (keep or delete saved data)

Direct commands: `sudo miner-monitor status | logs | restart | info | passwd | uninstall`.

## ESP8266 setup (Arduino IDE)

1. Install the Arduino IDE.
2. Add the ESP8266 board package:
   - File -> Preferences -> Additional Boards Manager URLs:
     `https://arduino.esp8266.com/stable/package_esp8266com_index.json`
   - Boards Manager: install **esp8266** by ESP8266 Community.
3. Library Manager: install **ArduinoJson** (version 6.x, by Benoit Blanchon).
   No DHT library is needed; the sketch reads DHT11 directly.
4. Open `esp8266/miner_monitor.ino`.
5. Edit the Configuration block at the top:
   ```cpp
   const char* WIFI_SSID = "YOUR_WIFI_NAME";
   const char* WIFI_PASS = "YOUR_WIFI_PASSWORD";
   const char* SERVER_URL = "http://YOUR_SERVER_IP:2727/api/report";
   const char* SERVER_ESP_URL = "http://YOUR_SERVER_IP:2727/api/esp";
   const char* SERVER_CMD_URL = "http://YOUR_SERVER_IP:2727/api/esp/command";
   const char* ESP_TOKEN = "REPLACE_WITH_ESP_TOKEN";
   ```
   Use the ESP token printed by the installer (or from `sudo miner-monitor info`).
   If you changed the panel port, use the same port in all three URLs.
6. Select board **NodeMCU 1.0 (ESP-12E Module)** and the correct COM port.
7. Click Upload.

The ESP scans the subnet at boot and every 60 seconds while no miner is found.
It does not need a miner IP list.

## ESP32 setup (Arduino IDE)

The project also includes `esp32/miner_monitor.ino` for ESP32 boards. It does the
same work as the ESP8266 sketch: scan the local `/24` subnet, read old/new miner
APIs, post data every 10 seconds, and report ESP device info every 30 seconds.

1. Install the Arduino IDE.
2. Add the ESP32 boards URL in File -> Preferences -> Additional Boards Manager URLs:
   `https://espressif.github.io/arduino-esp32/package_esp32_index.json`
3. In Boards Manager install **esp32** by Espressif Systems.
4. In Library Manager install **ArduinoJson** version 6.x by Benoit Blanchon.
   No DHT library is needed.
5. Open `esp32/miner_monitor.ino`.
6. Edit the Configuration block at the top with your WiFi, server URLs, and ESP token.
7. Select your ESP32 board (for example **ESP32 Dev Module**) and the correct port.
8. Click Upload.

ESP32 default pins in the sketch:
- DHT11 DATA -> GPIO4
- Relay IN1 -> GPIO26
- Relay IN2 -> GPIO27
- Relay module is active-LOW by default (`RELAY_ACTIVE_LOW = true`)

The ESP32 sketch uses the ESP32 task watchdog, so the long subnet scan does not
reset the board. It also retries WiFi every 30 seconds if WiFi is not found.

### Optional DHT11 sensor

- Data pin -> D4 (GPIO2), VCC -> 3V3, GND -> GND.
- A bare sensor needs a 10k resistor from DATA to 3V3. A module usually has one.
- Temperature and humidity appear on the ESP card in the panel.

### Miner API

- Read API (old firmware, port 4028) is enabled by default.
- New firmware uses port 4433.
- For panel write actions (restart, reboot, power off/on, pools), enable
  **Miner API Switch** in WhatsMinerTool -> Remote Ctrl, and set the miner admin
  password to the same value as the miner password in the installer
  (`MINER_PASSWORD`, default `admin`).

## Documentation

- English install guide: [docs/INSTALL.md](docs/INSTALL.md)
- راهنمای فارسی: [docs/INSTALL.fa.md](docs/INSTALL.fa.md)
- API reference: [docs/API.md](docs/API.md)
- Security notes: [docs/SECURITY.md](docs/SECURITY.md)
- Optional Temporal workflow: [temporal/README.md](temporal/README.md)

## Project structure

```
esp8266/miner_monitor.ino   ESP8266 sketch
esp32/miner_monitor.ino     ESP32 sketch
server/app.py               Flask server + API
server/templates/           Panel and login pages
server/static/              CSS and Vazirmatn fonts
server/manage.sh            Server management menu
server/webhooks.py          Optional Svix webhooks
temporal/                   Optional Temporal workflow for durable miner commands
install.sh                  One-line installer
docs/                       Install, API, and security docs
```

## Security notes

- The panel is served over plain HTTP. For internet use, put it behind an HTTPS
  reverse proxy (Caddy, Nginx) or use an SSH tunnel.
- ESP endpoints require the `X-ESP-Token` header.
- Do not share `/etc/miner-monitor.env`, `/var/lib/miner-monitor/esp_token`, or
  your edited sketch. They contain secrets.

## License

MIT. See [LICENSE](LICENSE).
