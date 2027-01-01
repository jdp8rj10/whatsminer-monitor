# API Reference

Base URL: `http://SERVER_IP:2727`

The panel login path is `/m1191/login`. Unknown paths return `404`.

## Authentication

- Panel/API routes (except the ESP routes below) need the session cookie from
  `POST /m1191/login`.
- All state-changing requests (`POST`, `PUT`, `PATCH`, `DELETE`) from the panel
  need the CSRF token. Send it in the `X-CSRF-Token` header or as the `csrf`
  form field. The panel page stores it in `const CSRF`.
- ESP routes need the header `X-ESP-Token: <ESP_TOKEN>`.

## ESP routes

### `POST /api/report`

Header: `X-ESP-Token`. Body: JSON with miner data.

```json
{ "ip": "192.168.1.10", "summary": {}, "pools": [], "edevs": [] }
```

For an offline marker:

```json
{ "ip": "192.168.1.10", "offline": true, "error": "unreachable" }
```

Response: `{ "ok": true }`. Errors: `400` invalid JSON/IP, `403` bad token,
`413` body larger than 64 KB.

### `POST /api/esp`

Header: `X-ESP-Token`. Body: JSON with ESP device info. Common fields:
`chip_id`, `mac`, `ssid`, `rssi`, `ip`, `heap_free`, `uptime`, `subnet`,
`dht_temp`, `dht_hum`, `sketch_md5`, `build`, and others.

The `subnet` field (for example `"192.168.1."`) removes stored miners from old
subnets.

### `GET|POST /api/esp/command`

Header: `X-ESP-Token`. The ESP reads pending refresh commands and sends
`?ack=<seq>` to confirm. Response:
`{ "refresh_seq": <seq or 0>, "relay": { "1": false, "2": false } }`.
The `relay` object is the desired state of the two relay channels.

## Relay routes

### `GET /api/relay`

Returns `{ "ok": true, "relay": { "1": false, "2": false } }`.

### `POST /api/relay`

Header: session cookie and `X-CSRF-Token`. Body for one channel:

```json
{ "channel": 1, "state": true }
```

`channel` is `1` or `2`. You can also send `{ "relay": { "1": true, "2": false } }`.
Other channel numbers return `400`.

## History route

### `GET /api/history?key=<key>`

Returns `{ "ok": true, "key": "...", "points": [[unix_time, value], ...] }`.

Keys:

- `counts`: number of online miners.
- `esp:<metric>`: `online`, `rssi`, `vcc`, `temp`, `hum`, or `cpu`.
- `miner:<ip>:<metric>`: `online`, `temp`, or `hash`.
- `miner:<ip>:chip:<index>`: chip temperature.

History is kept for 14 days and capped at 900 points per series (older points
are averaged in pairs).

## Panel routes (session + CSRF on writes)

| Method | Path | Description |
| --- | --- | --- |
| `POST` | `/m1191/login` | Login form (`username`, `password`, `csrf`) |
| `POST` | `/m1191/logout` | Logout (needs CSRF) |
| `GET` | `/api/miners` | List of miners with status, including accepted/rejected share counts |
| `GET` | `/api/esp` | ESP device info, online state, and relay state |
| `GET` | `/api/relay` | Relay desired state |
| `POST` | `/api/relay` | Set relay channel state |
| `GET` | `/api/history?key=...` | Time-series points for charts |
| `POST` | `/api/refresh` | Ask the ESP to poll all miners now |
| `GET` | `/api/refresh/status?seq=N` | Check whether refresh `N` is done |
| `GET` | `/api/miner_events` | Reset/action event log |
| `POST` | `/api/miner_events/clear` | Clear the event log |
| `POST` | `/api/miner/<ip>/restart` | Restart cgminer/btminer |
| `POST` | `/api/miner/<ip>/reboot` | Reboot the miner |
| `POST` | `/api/miner/<ip>/power_off` | Power off hashrate boards |
| `POST` | `/api/miner/<ip>/power_on` | Power on hashrate boards |
| `POST` | `/api/miner/<ip>/pools` | Update up to 3 pools |

Miner write routes only accept an IPv4 address that already exists in the
server state. Otherwise they return `404`.

Pool update body:

```json
{
  "pools": [
    { "url": "stratum+tcp://pool:3333", "user": "worker", "pass": "x" }
  ]
}
```

## Unauthenticated responses

- `GET /` and unknown paths: `404` plain text `Not Found`.
- `/m1191` or `/m1191/*` without a session: redirect to `/m1191/login`.
- `/api/*` without a session: `401` `{ "ok": false, "error": "unauthorized" }`.
- Write request without valid CSRF: `403` `{ "ok": false, "error": "csrf" }`.
- ESP route without valid token: `403` `{ "ok": false, "error": "forbidden" }`.
