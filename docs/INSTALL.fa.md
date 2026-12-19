# راهنمای نصب (فارسی)

## سرور (VPS اوبونتو)
1. مخزن را کلون کنید.
2. `sudo bash install.sh` را اجرا کنید.
3. به سوالات پاسخ دهید (توکن/ایدی تلگرام اختیاری).
4. پنل: `http://IP_SERVER:2727/m1191/`

## ESP8266 (Arduino IDE)
1. بسته ESP8266 و کتابخانه ArduinoJson را نصب کنید.
2. فایل `esp8266/miner_monitor.ino` را باز کنید.
3. در صورت نیاز `WIFI_SSID`, `WIFI_PASS`, `SERVER_URL`, `MINER_IPS` را ویرایش کنید.
4. برد: NodeMCU 1.0 (ESP-12E Module)، پورت COM5.
5. آپلود کنید.

## فعال‌سازی API ماینر
- رمز admin را با WhatsMinerTool تغییر دهید (می‌تواند admin بماند).
- از Remote Ctrl گزینه Miner API Switch را Enable کنید.
- API خواندنی به صورت پیش‌فرض فعال است.

## نصب سریع یک خطی (سرور)
```
curl -fsSL https://raw.githubusercontent.com/OWNER/REPO/main/install.sh | sudo bash
```