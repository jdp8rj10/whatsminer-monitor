# Installation Guide (English)

## 1. Server (Ubuntu / Debian VPS)

### Option A: one-line install (recommended)

```bash
curl -fsSL https://raw.githubusercontent.com/jdp8rj10/whatsminer-monitor/main/install.sh | sudo bash
```

You do not need to install packages or clone the project first. The script
downloads the project and installs every dependency itself.

### Option B: clone and run

```bash
sudo apt-get update && sudo apt-get install -y git
git clone https://github.com/jdp8rj10/whatsminer-monitor.git
cd whatsminer-monitor
sudo bash install.sh
```

### Installer prompts

| Prompt | Default | Notes |
| --- | --- | --- |
| Panel username | `admin` | Login name for the web panel |
| Panel password | random | Press Enter to accept the generated password |
| Miner admin password | `admin` | Must match the Whatsminer admin password |
| Panel port | `2727` | TCP port of the web panel |
| Telegram bot token | empty | Optional; press Enter to skip |
| Telegram chat id | empty | Optional; press Enter to skip |
| ESP token | empty | Optional; press Enter to generate a new one |

At the end the installer prints:

- Panel URL: `http://SERVER_IP:2727/m1191/`
- Panel username and password
- ESP token (needed for the ESP8266 sketch)

The installer creates:

- `/opt/miner-monitor/` - application files
- `/etc/miner-monitor.env` - settings (mode 600)
- `/var/lib/miner-monitor/` - data and secrets (`data.json`, `esp.json`,
  `esp_token`, `secret_key`)
- `/etc/systemd/system/miner-monitor.service`
- `/usr/local/bin/miner-monitor` - management menu

If `ufw` is active, the panel port is opened automatically. On cloud VPS
providers, also open the panel TCP port in the provider firewall.

### After installation

1. Open `http://SERVER_IP:2727/m1191/`.
2. Log in with the panel username and password.
3. After a correct login the session lasts 30 days.
4. `/` returns `404` on purpose. Only `/m1191/` opens the panel.
5. Continue with ESP8266 setup below.

## 2. ESP8266 setup

### Hardware

- NodeMCU 1.0 (ESP-12E) or another ESP8266 board with 4 MB flash.
- Optional DHT11 sensor: DATA -> D4 (GPIO2), VCC -> 3V3, GND -> GND.
  A bare sensor needs a 10k pull-up resistor from DATA to 3V3.
- Optional 2-channel 5V relay module: VCC -> 5V (VIN), GND -> GND, IN1 -> D5 (GPIO14),
  IN2 -> D6 (GPIO12). Most modules are active-LOW (LOW = relay on). If your module is
  active-HIGH, set `RELAY_ACTIVE_LOW = false` in the sketch. Power the relay coil from
  a separate 5V supply if the module has a JD-VCC jumper and the board resets.

### Arduino IDE

1. Install Arduino IDE.
2. Add the ESP8266 boards URL in File -> Preferences:
   `https://arduino.esp8266.com/stable/package_esp8266com_index.json`
3. In Boards Manager install **esp8266** by ESP8266 Community.
4. In Library Manager install **ArduinoJson** version 6.x by Benoit Blanchon.
   No DHT library is needed.
5. Open `esp8266/miner_monitor.ino`.
6. Edit the Configuration block:

```cpp
const char* WIFI_SSID = "YOUR_WIFI_NAME";
const char* WIFI_PASS = "YOUR_WIFI_PASSWORD";
const char* SERVER_URL = "http://YOUR_SERVER_IP:2727/api/report";
const char* SERVER_ESP_URL = "http://YOUR_SERVER_IP:2727/api/esp";
const char* SERVER_CMD_URL = "http://YOUR_SERVER_IP:2727/api/esp/command";
const char* ESP_TOKEN = "REPLACE_WITH_ESP_TOKEN";
```

- `SERVER_IP`: public IP of the VPS. Use the panel port in all three URLs.
- `ESP_TOKEN`: value printed by the installer, or run
  `sudo miner-monitor info` on the server. You can also read
  `/var/lib/miner-monitor/esp_token`.
7. Select board **NodeMCU 1.0 (ESP-12E Module)** and the correct port.
8. Click Upload.

The ESP scans `x.x.x.1` to `x.x.x.254` on its own subnet at boot. If no miner is
found, it scans again every 60 seconds. It polls miners every 10 seconds and
posts device info every 30 seconds.

## 2.1 ESP32 setup

### Hardware

- ESP32 board with 4 MB flash (for example ESP32 Dev Module).
- Optional DHT11 sensor: DATA -> GPIO4, VCC -> 3V3, GND -> GND.
  A bare sensor needs a 10k pull-up resistor from DATA to 3V3.
- Optional 2-channel 5V relay module: VCC -> 5V (VIN), GND -> GND, IN1 -> GPIO26,
  IN2 -> GPIO27. Most modules are active-LOW (LOW = relay on). If your module is
  active-HIGH, set `RELAY_ACTIVE_LOW = false` in the sketch. Power the relay coil
  from a separate 5V supply if the module has a JD-VCC jumper and the board resets.

### Arduino IDE

1. Install Arduino IDE.
2. Add the ESP32 boards URL in File -> Preferences:
   `https://espressif.github.io/arduino-esp32/package_esp32_index.json`
3. In Boards Manager install **esp32** by Espressif Systems.
4. In Library Manager install **ArduinoJson** version 6.x by Benoit Blanchon.
   No DHT library is needed.
5. Open `esp32/miner_monitor.ino`.
6. Edit the Configuration block:

```cpp
const char* WIFI_SSID = "YOUR_WIFI_NAME";
const char* WIFI_PASS = "YOUR_WIFI_PASSWORD";
const char* SERVER_URL = "http://YOUR_SERVER_IP:2727/api/report";
const char* SERVER_ESP_URL = "http://YOUR_SERVER_IP:2727/api/esp";
const char* SERVER_CMD_URL = "http://YOUR_SERVER_IP:2727/api/esp/command";
const char* ESP_TOKEN = "REPLACE_WITH_ESP_TOKEN";
```

- `SERVER_IP`: public IP of the VPS. Use the panel port in all three URLs.
- `ESP_TOKEN`: value printed by the installer, or run
  `sudo miner-monitor info` on the server.
7. Select your ESP32 board and the correct port.
8. Click Upload.

The ESP32 scans `x.x.x.1` to `x.x.x.254` on its own subnet at boot. If no miner is
found, it scans again every 60 seconds. It polls miners every 10 seconds and
posts device info every 30 seconds. WiFi is retried every 30 seconds if it is not
found at boot.

## 3. Miner preparation

- Old firmware uses the API on port 4028 (read API on by default).
- New firmware uses the API on port 4433.
- For panel actions (restart, reboot, power off/on, update pools):
  1. Enable **Miner API Switch** in WhatsMinerTool -> Remote Ctrl.
  2. Set the miner admin password to the same value as the miner password in the
     panel (`MINER_PASSWORD` in `/etc/miner-monitor.env`).

## 4. Server management menu

Run `sudo miner-monitor` to open the menu:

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

Direct commands:

```bash
sudo miner-monitor status
sudo miner-monitor logs
sudo miner-monitor restart
sudo miner-monitor info
sudo miner-monitor passwd
sudo miner-monitor uninstall
```

## 5. Security setup

- The panel uses plain HTTP. For internet use, put it behind an HTTPS reverse
  proxy (Caddy or Nginx) or use an SSH tunnel.
- The password is stored as a PBKDF2 hash in `/etc/miner-monitor.env`.
- The login page has CSRF protection and a lockout after 5 wrong passwords from
  one IP for 5 minutes.
- Changing the username or password logs out all old sessions.
- Keep `/etc/miner-monitor.env`, `/var/lib/miner-monitor/esp_token`, and your
  edited sketch private.

## 6. Troubleshooting

- **Panel does not open:** check the service (`sudo miner-monitor status`), the
  port, and the VPS firewall (cloud firewall and `ufw`).
- **ESP card is offline:** check WiFi credentials, `SERVER_URL` IP/port, and that
  `ESP_TOKEN` matches the server value. The server answers `403` on a wrong token.
- **No miner cards:** make sure the ESP and miners are on the same `/24` subnet.
  Check serial output at 115200 baud for `miner found:` lines.
- **Write actions fail:** enable Miner API Switch and check `MINER_PASSWORD`.
- **Relay does not switch or works in reverse:** check the IN1/IN2 wiring (D5/D6) and
  the `RELAY_ACTIVE_LOW` setting. The relay keeps its last state in `/var/lib/miner-monitor/relay.json`.
- **Relay change fails with 403:** refresh the panel page (CSRF token changed).
- **Miner shows offline:** the panel marks a miner offline after 60 seconds
  without new data. Check the ESP logs and miner power/network.
- **View logs:** `sudo miner-monitor logs` or
  `journalctl -u miner-monitor -n 100 --no-pager`.

## 7. Uninstall

```bash
sudo miner-monitor uninstall
```

The uninstaller asks whether to keep or delete `/var/lib/miner-monitor`.
