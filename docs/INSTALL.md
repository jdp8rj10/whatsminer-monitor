# Installation Guide

## Server (Ubuntu VPS)
1. Clone the repo.
2. Run `sudo bash install.sh`.
3. Answer prompts (Telegram token/chat id optional).
4. Panel: `http://SERVER_IP:2727/m1191/`

## ESP8266 (Arduino IDE)
1. Install ESP8266 board package and libraries: ArduinoJson.
2. Open `esp8266/miner_monitor.ino`.
3. Edit `WIFI_SSID`, `WIFI_PASS`, `SERVER_URL`, `MINER_IPS` if needed.
4. Select board: NodeMCU 1.0 (ESP-12E Module), port COM5.
5. Upload.

## Miner API enable
- Change admin password via WhatsMinerTool (can remain admin).
- Enable Miner API Switch via WhatsMinerTool Remote Ctrl.
- Read API is enabled by default.

## One-line install (server)
```
curl -fsSL https://raw.githubusercontent.com/OWNER/REPO/main/install.sh | sudo bash
```