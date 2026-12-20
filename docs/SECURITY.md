# Security Notes

## What is protected

- **Hidden panel path:** `/m1191` is the only panel path. `/` and unknown paths
  return `404`, so they do not reveal the panel location.
- **Login:** username and password are checked on the server. The password is
  stored as a PBKDF2 hash in `/etc/miner-monitor.env`.
- **Lockout:** 5 wrong passwords from one IP lock that IP for 5 minutes.
- **Sessions:** cookie is `HttpOnly` and `SameSite=Lax`, valid for 30 days.
  Changing the username or password invalidates all old sessions.
- **CSRF:** all panel write requests need a valid CSRF token.
- **ESP token:** `/api/report`, `/api/esp`, and `/api/esp/command` need the
  `X-ESP-Token` header. The token is random and stored with mode 600.
- **Input checks:** miner IPs must be valid IPv4 and must exist in the stored
  state before any write command is sent.
- **Request size:** bodies are limited to 64 KB.
- **Headers:** CSP, `X-Content-Type-Options`, `X-Frame-Options: DENY`,
  `Referrer-Policy`, and `Permissions-Policy` are set. The server name header is
  masked.
- **Secrets:** the app creates a random Flask secret key in
  `/var/lib/miner-monitor/secret_key`, and a random ESP token in
  `/var/lib/miner-monitor/esp_token` if not set in the env file.

## Known limits

- The panel is plain HTTP. Passwords and cookies travel unencrypted over the
  network. Put it behind an HTTPS reverse proxy or an SSH tunnel for internet
  use.
- When you use HTTPS, add `PANEL_COOKIE_SECURE=1` to `/etc/miner-monitor.env`
  and restart the service.
- Inline scripts/styles use `'unsafe-inline'` in the CSP because the templates
  contain inline JavaScript.
- Login lockout is kept in memory per server process. A restart clears it.
- ESP traffic is plain HTTP with a shared token. Use it on a trusted network or
  a VPN if the link is not trusted.

## Secret files (do not commit or share)

- `/etc/miner-monitor.env` - panel hash, miner password, Telegram token, ESP token
- `/var/lib/miner-monitor/esp_token`
- `/var/lib/miner-monitor/secret_key`
- `/var/lib/miner-monitor/panel_auth.json`
- Your edited `esp8266/miner_monitor.ino` (WiFi password, server IP, ESP token)

The repository `.gitignore` excludes local secret and data files.
