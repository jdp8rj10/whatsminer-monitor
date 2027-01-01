# راهنمای نصب (فارسی)

## ۱. سرور (VPS اوبونتو / دبیان)

### روش الف: نصب یک‌خطی (پیشنهادی)

```bash
curl -fsSL https://raw.githubusercontent.com/jdp8rj10/whatsminer-monitor/main/install.sh | sudo bash
```

قبل از نصب لازم نیست چیزی روی سرور نصب کنید یا پروژه را کلون کنید. اسکریپت خودش
پروژه را دانلود می‌کند و همه پیش‌نیازها را نصب می‌کند.

### روش ب: کلون و اجرا

```bash
sudo apt-get update && sudo apt-get install -y git
git clone https://github.com/jdp8rj10/whatsminer-monitor.git
cd whatsminer-monitor
sudo bash install.sh
```

### سوال‌های نصب

| سوال | پیش‌فرض | توضیح |
| --- | --- | --- |
| یوزر پنل | `admin` | نام ورود به پنل وب |
| رمز پنل | تصادفی | با Enter رمز ساخته‌شده را قبول کنید |
| رمز ادمین ماینرها | `admin` | باید با رمز ادمین Whatsminer یکی باشد |
| پورت پنل | `2727` | پورت TCP پنل وب |
| توکن ربات تلگرام | خالی | اختیاری؛ با Enter رد کنید |
| چت‌آیدی تلگرام | خالی | اختیاری؛ با Enter رد کنید |
| توکن ESP | خالی | اختیاری؛ با Enter توکن جدید ساخته می‌شود |

در پایان اسکریپت این‌ها را چاپ می‌کند:

- آدرس پنل: `http://IP_SERVER:2727/m1191/`
- یوزر و رمز پنل
- توکن ESP (برای اسکچ ESP8266 لازم است)

فایل‌هایی که ساخته می‌شوند:

- `/opt/miner-monitor/` - فایل‌های برنامه
- `/etc/miner-monitor.env` - تنظیمات (دسترسی 600)
- `/var/lib/miner-monitor/` - داده‌ها و رمزها (`data.json`، `esp.json`،
  `esp_token`، `secret_key`)
- `/etc/systemd/system/miner-monitor.service`
- `/usr/local/bin/miner-monitor` - منوی مدیریت

اگر فایروال `ufw` فعال باشد، پورت پنل خودکار باز می‌شود. در سرورهای ابری، پورت
TCP پنل را در فایروال پنل سرور هم باز کنید.

### بعد از نصب

1. آدرس `http://IP_SERVER:2727/m1191/` را باز کنید.
2. با یوزر و رمز پنل وارد شوید.
3. بعد از یک بار ورود درست، نشست ۳۰ روز می‌ماند.
4. مسیر `/` عمداً `404` می‌دهد. فقط `/m1191/` پنل را باز می‌کند.
5. حالا ESP8266 را طبق بخش بعدی تنظیم کنید.

## ۲. راه‌اندازی ESP8266

### سخت‌افزار

- برد NodeMCU 1.0 (ESP-12E) یا برد ESP8266 دیگر با فلش 4 مگابایت.
- سنسور DHT11 (اختیاری): DATA -> D4 (GPIO2)، VCC -> 3V3، GND -> GND.
  سنسور خام به مقاومت 10k بین DATA و 3V3 نیاز دارد.
- ماژول رله ۲ کاناله ۵ ولت (اختیاری): VCC -> 5V (VIN)، GND -> GND، IN1 -> D5 (GPIO14)،
  IN2 -> D6 (GPIO12). بیشتر ماژول‌ها active-LOW هستند (LOW = رله روشن). اگر ماژول شما
  active-HIGH است، در اسکچ مقدار `RELAY_ACTIVE_LOW = false` را بگذارید. اگر ماژول
  جامپر JD-VCC دارد و برد ریست می‌شود، تغذیه بوبین رله را جدا بگذارید.

### Arduino IDE

1. Arduino IDE را نصب کنید.
2. آدرس بوردهای ESP8266 را در File -> Preferences اضافه کنید:
   `https://arduino.esp8266.com/stable/package_esp8266com_index.json`
3. در Boards Manager بسته **esp8266** از ESP8266 Community را نصب کنید.
4. در Library Manager کتابخانه **ArduinoJson** نسخه 6.x از Benoit Blanchon را
   نصب کنید. برای DHT11 کتابخانه لازم نیست.
5. فایل `esp8266/miner_monitor.ino` را باز کنید.
6. بخش Configuration را ویرایش کنید:

```cpp
const char* WIFI_SSID = "YOUR_WIFI_NAME";
const char* WIFI_PASS = "YOUR_WIFI_PASSWORD";
const char* SERVER_URL = "http://YOUR_SERVER_IP:2727/api/report";
const char* SERVER_ESP_URL = "http://YOUR_SERVER_IP:2727/api/esp";
const char* SERVER_CMD_URL = "http://YOUR_SERVER_IP:2727/api/esp/command";
const char* ESP_TOKEN = "REPLACE_WITH_ESP_TOKEN";
```

- `SERVER_IP`: IP عمومی سرور مجازی. پورت پنل را در هر سه آدرس بگذارید.
- `ESP_TOKEN`: همان مقداری که اسکریپت نصب چاپ کرد، یا در سرور دستور
  `sudo miner-monitor info` را بزنید. فایل `/var/lib/miner-monitor/esp_token`
  هم همین مقدار است.
7. برد **NodeMCU 1.0 (ESP-12E Module)** و پورت درست را انتخاب کنید.
8. Upload را بزنید.

ESP در زمان روشن شدن بازه `x.x.x.1` تا `x.x.x.254` ساب‌نت خودش را اسکن می‌کند.
اگر ماینری پیدا نشود، هر ۶۰ ثانیه دوباره اسکن می‌کند. هر ۱۰ ثانیه ماینرها را
می‌خواند و هر ۳۰ ثانیه اطلاعات خودش را می‌فرستد.

## ۲.۱ راه‌اندازی ESP32

### سخت‌افزار

- برد ESP32 با فلش 4 مگابایت (مثلاً ESP32 Dev Module).
- سنسور DHT11 (اختیاری): DATA -> GPIO4، VCC -> 3V3، GND -> GND.
  سنسور خام به مقاومت 10k بین DATA و 3V3 نیاز دارد.
- ماژول رله ۲ کاناله ۵ ولت (اختیاری): VCC -> 5V (VIN)، GND -> GND، IN1 -> GPIO26،
  IN2 -> GPIO27. بیشتر ماژول‌ها active-LOW هستند (LOW = رله روشن). اگر ماژول شما
  active-HIGH است، در اسکچ مقدار `RELAY_ACTIVE_LOW = false` را بگذارید.

### Arduino IDE

1. Arduino IDE را نصب کنید.
2. آدرس بوردهای ESP32 را در File -> Preferences اضافه کنید:
   `https://espressif.github.io/arduino-esp32/package_esp32_index.json`
3. در Boards Manager بسته **esp32** از Espressif Systems را نصب کنید.
4. در Library Manager کتابخانه **ArduinoJson** نسخه 6.x از Benoit Blanchon را
   نصب کنید. برای DHT11 کتابخانه لازم نیست.
5. فایل `esp32/miner_monitor.ino` را باز کنید.
6. بخش Configuration را ویرایش کنید:

```cpp
const char* WIFI_SSID = "YOUR_WIFI_NAME";
const char* WIFI_PASS = "YOUR_WIFI_PASSWORD";
const char* SERVER_URL = "http://YOUR_SERVER_IP:2727/api/report";
const char* SERVER_ESP_URL = "http://YOUR_SERVER_IP:2727/api/esp";
const char* SERVER_CMD_URL = "http://YOUR_SERVER_IP:2727/api/esp/command";
const char* ESP_TOKEN = "REPLACE_WITH_ESP_TOKEN";
```

- `SERVER_IP`: IP عمومی سرور مجازی. پورت پنل را در هر سه آدرس بگذارید.
- `ESP_TOKEN`: همان مقداری که اسکریپت نصب چاپ کرد، یا `sudo miner-monitor info`.
7. برد ESP32 و پورت درست را انتخاب کنید.
8. Upload را بزنید.

ESP32 در زمان روشن شدن بازه `x.x.x.1` تا `x.x.x.254` ساب‌نت خودش را اسکن می‌کند.
اگر ماینری پیدا نشود، هر ۶۰ ثانیه دوباره اسکن می‌کند. هر ۱۰ ثانیه ماینرها را
می‌خواند و هر ۳۰ ثانیه اطلاعات خودش را می‌فرستد. اگر WiFi پیدا نشود، هر ۳۰
ثانیه دوباره تلاش می‌کند.

## ۳. آماده‌سازی ماینر

- فریم‌ور قدیمی از API پورت 4028 استفاده می‌کند (API خواندنی پیش‌فرض فعال است).
- فریم‌ور جدید از API پورت 4433 استفاده می‌کند.
- برای فرمان‌های پنل (ری‌استارت، ریبوت، خاموش/روشن، تغییر استخرها):
  1. در WhatsMinerTool -> Remote Ctrl گزینه **Miner API Switch** را فعال کنید.
  2. رمز ادمین ماینر را با رمز ماینر پنل (`MINER_PASSWORD` در
     `/etc/miner-monitor.env`) یکی کنید.

## ۴. منوی مدیریت سرور

دستور `sudo miner-monitor` منو را باز می‌کند:

1. وضعیت سرویس
2. ری‌استارت سرویس
3. ۶۰ خط آخر لاگ
4. تغییر یوزر پنل
5. تغییر رمز پنل (Enter = تصادفی)
6. تغییر رمز ادمین ماینرها
7. تغییر پورت پنل
8. تنظیم توکن و چت‌آیدی تلگرام
9. نمایش آدرس پنل، اطلاعات ورود و توکن ESP
10. نمایش توکن ESP
11. لغو نصب (با انتخاب نگه داشتن یا حذف داده‌ها)

دستور مستقیم:

```bash
sudo miner-monitor status
sudo miner-monitor logs
sudo miner-monitor restart
sudo miner-monitor info
sudo miner-monitor passwd
sudo miner-monitor uninstall
```

## ۵. تنظیمات امنیتی

- پنل روی HTTP ساده است. برای استفاده روی اینترنت، آن را پشت پروکسی معکوس HTTPS
  (Caddy یا Nginx) بگذارید یا از تونل SSH استفاده کنید.
- رمز به‌صورت هش PBKDF2 در `/etc/miner-monitor.env` ذخیره می‌شود.
- صفحه ورود محافظت CSRF دارد. بعد از ۵ رمز اشتباه از یک IP، ورود ۵ دقیقه قفل
  می‌شود.
- تغییر یوزر یا رمز، همه ورودهای قبلی را باطل می‌کند.
- فایل `/etc/miner-monitor.env`، فایل `/var/lib/miner-monitor/esp_token` و اسکچ
  ویرایش‌شده را جایی منتشر نکنید.

## ۶. رفع مشکل

- **پنل باز نمی‌شود:** وضعیت سرویس را با `sudo miner-monitor status` ببینید، پورت
  و فایروال سرور (فایروال ابری و `ufw`) را بررسی کنید.
- **کارت ESP آفلاین است:** یوزر/رمز WiFi، IP و پورت `SERVER_URL` را بررسی کنید و
  مطمئن شوید `ESP_TOKEN` با مقدار سرور یکی است. سرور برای توکن اشتباه `403` می‌دهد.
- **هیچ ماینری نمایش داده نمی‌شود:** ESP و ماینرها باید در یک ساب‌نت `/24` باشند.
  خروجی سریال با سرعت 115200 را ببینید و خط‌های `miner found:` را بررسی کنید.
- **فرمان‌های نوشتنی خطا می‌دهند:** Miner API Switch را فعال کنید و
  `MINER_PASSWORD` را بررسی کنید.
- **رله عمل نمی‌کند یا برعکس کار می‌کند:** سیم‌های IN1/IN2 (پایه D5/D6) و مقدار
  `RELAY_ACTIVE_LOW` را بررسی کنید. آخرین وضعیت رله در
  `/var/lib/miner-monitor/relay.json` ذخیره می‌شود.
- **تغییر رله خطای 403 می‌دهد:** صفحه پنل را تازه کنید (توکن CSRF عوض شده است).
- **ماینر آفلاین نشان داده می‌شود:** پنل بعد از ۶۰ ثانیه بدون داده جدید، ماینر را
  آفلاین می‌کند. لاگ ESP و برق/شبکه ماینر را بررسی کنید.
- **دیدن لاگ‌ها:** `sudo miner-monitor logs` یا
  `journalctl -u miner-monitor -n 100 --no-pager`.

## ۷. لغو نصب

```bash
sudo miner-monitor uninstall
```

اسکریپت می‌پرسد که داده‌های `/var/lib/miner-monitor` بماند یا حذف شود.
