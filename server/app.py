# -*- coding: utf-8 -*-
import hashlib
import hmac
import ipaddress
import json
import os
import secrets
import socket
import ssl
import subprocess
import threading
import time
from datetime import datetime, timedelta

import requests
import webhooks
from flask import Flask, Response, jsonify, redirect, render_template, request, session
from werkzeug.security import check_password_hash

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
DATA_DIR = os.environ.get("MINER_DATA_DIR", "/var/lib/miner-monitor")
ENV_FILE = os.environ.get("MINER_ENV_FILE", "/etc/miner-monitor.env")
DATA_FILE = os.path.join(DATA_DIR, "data.json")

def _ssl_cert_present():
    try:
        with open(ENV_FILE, "r", encoding="utf-8") as f:
            for line in f:
                line = line.rstrip("\n")
                if line.startswith("SSL_CERT="):
                    val = line.split("=", 1)[1].strip()
                    return bool(val) and os.path.exists(val)
    except Exception:
        pass
    v = os.environ.get("SSL_CERT", "").strip()
    return bool(v) and os.path.exists(v)
os.makedirs(DATA_DIR, exist_ok=True)

app = Flask(__name__, template_folder=os.path.join(BASE_DIR, "templates"),
            static_folder=os.path.join(BASE_DIR, "static"))

# In-memory state: ip -> {payload, received_at}
STATE = {}
STATE_LOCK = threading.Lock()

# ESP8266 device state (info, last_seen, source ip)
ESP_FILE = os.path.join(DATA_DIR, "esp.json")
ESP_STATE = {"info": {}, "last_seen": 0, "source": None}
ESP_LOCK = threading.Lock()
ESP_SAVE_AT = 0

# Miner restart/reset event log (with clear)
EVENTS_FILE = os.path.join(DATA_DIR, "miner_events.json")
EVENTS = []
EVENTS_LOCK = threading.Lock()
EVENT_MAX = 200

# Manual refresh request to the ESP8266 (command channel)
REFRESH = {"seq": 0, "requested_at": 0, "done_seq": 0, "done_at": 0}
REFRESH_LOCK = threading.Lock()

def load_events():
    global EVENTS
    try:
        with open(EVENTS_FILE, "r", encoding="utf-8") as f:
            d = json.load(f)
        EVENTS = d if isinstance(d, list) else []
    except Exception:
        EVENTS = []

def save_events():
    try:
        with open(EVENTS_FILE, "w", encoding="utf-8") as f:
            json.dump(EVENTS, f, ensure_ascii=False)
    except Exception:
        pass

def add_event(ip, kind, detail, ok=True):
    ev = {
        "id": int(time.time() * 1000),
        "time": now(),
        "ip": str(ip),
        "kind": str(kind),
        "detail": str(detail or ""),
        "ok": bool(ok),
    }
    with EVENTS_LOCK:
        EVENTS.append(ev)
        if len(EVENTS) > EVENT_MAX:
            del EVENTS[:-EVENT_MAX]
        save_events()
    webhooks.send_event_async("miner.event", ev)

def _summary_dict(payload):
    s = payload.get("summary") if isinstance(payload, dict) else None
    if isinstance(s, list):
        s = s[0] if s else {}
    return s if isinstance(s, dict) else {}

def _payload_elapsed(payload):
    s = _summary_dict(payload)
    v = s.get("elapsed", s.get("Elapsed"))
    try:
        return int(float(v)) if v is not None else None
    except (TypeError, ValueError):
        return None

TELEGRAM_TOKEN = os.environ.get("TELEGRAM_BOT_TOKEN", "").strip()
TELEGRAM_CHAT = os.environ.get("TELEGRAM_CHAT_ID", "").strip()
MINER_PASSWORD = os.environ.get("MINER_PASSWORD", "admin").strip()
PORT = int(os.environ.get("MINER_PORT", "2727"))
PANEL_PATH = "/m1191"

def _load_esp_token():
    tok = os.environ.get("ESP_TOKEN", "").strip()
    if tok:
        return tok
    path = os.path.join(DATA_DIR, "esp_token")
    try:
        with open(path, "r", encoding="utf-8") as f:
            tok = f.read().strip()
    except Exception:
        tok = ""
    if not tok:
        tok = secrets.token_hex(24)
        try:
            with open(path, "w", encoding="utf-8") as f:
                f.write(tok)
            os.chmod(path, 0o600)
        except Exception:
            pass
    return tok

ESP_TOKEN = _load_esp_token()

def _load_secret_key():
    key = os.environ.get("SECRET_KEY", "").strip()
    if key:
        return key
    path = os.path.join(DATA_DIR, "secret_key")
    try:
        with open(path, "r", encoding="utf-8") as f:
            key = f.read().strip()
    except Exception:
        key = ""
    if not key:
        key = secrets.token_hex(32)
        try:
            with open(path, "w", encoding="utf-8") as f:
                f.write(key)
            os.chmod(path, 0o600)
        except Exception:
            pass
    return key


PANEL_USER = os.environ.get("PANEL_USER", "admin").strip() or "admin"
PANEL_PASSWORD_HASH = os.environ.get("PANEL_PASSWORD_HASH", "").strip()
PANEL_PASSWORD = os.environ.get("PANEL_PASSWORD", "").strip()
if not PANEL_PASSWORD_HASH and not PANEL_PASSWORD:
    # fallback when the env vars are missing: keep a generated password in DATA_DIR
    _auth_file = os.path.join(DATA_DIR, "panel_auth.json")
    try:
        with open(_auth_file, "r", encoding="utf-8") as _f:
            PANEL_PASSWORD = (json.load(_f).get("password") or "").strip()
    except Exception:
        PANEL_PASSWORD = ""
    if not PANEL_PASSWORD:
        PANEL_PASSWORD = secrets.token_hex(6)
        try:
            with open(_auth_file, "w", encoding="utf-8") as _f:
                json.dump({"password": PANEL_PASSWORD}, _f)
            os.chmod(_auth_file, 0o600)
        except Exception:
            pass
    print("Panel login: user=%s password=%s" % (PANEL_USER, PANEL_PASSWORD))

AUTH_VERSION = hashlib.sha256(
    (PANEL_USER + "|" + (PANEL_PASSWORD_HASH or PANEL_PASSWORD)).encode("utf-8")
).hexdigest()[:20]

app.config.update(
    SECRET_KEY=_load_secret_key(),
    SESSION_COOKIE_NAME="miner_session",
    SESSION_COOKIE_HTTPONLY=True,
    SESSION_COOKIE_SAMESITE="Lax",
    SESSION_COOKIE_SECURE=(os.environ.get("PANEL_COOKIE_SECURE", "").strip() == "1") or _ssl_cert_present(),
    PERMANENT_SESSION_LIFETIME=timedelta(days=30),
    MAX_CONTENT_LENGTH=64 * 1024,
)

ALERT_COOLDOWN = 300  # seconds
LAST_ALERT = {}


def load_state():
    global STATE
    try:
        with open(DATA_FILE, "r", encoding="utf-8") as f:
            STATE = json.load(f)
    except Exception:
        STATE = {}


def save_state():
    try:
        with open(DATA_FILE, "w", encoding="utf-8") as f:
            json.dump(STATE, f, ensure_ascii=False)
    except Exception:
        pass


def load_esp():
    global ESP_STATE
    try:
        with open(ESP_FILE, "r", encoding="utf-8") as f:
            d = json.load(f)
        if isinstance(d, dict):
            ESP_STATE = {
                "info": d.get("info") if isinstance(d.get("info"), dict) else {},
                "last_seen": d.get("last_seen") or 0,
                "source": d.get("source"),
            }
    except Exception:
        pass


def save_esp():
    try:
        with open(ESP_FILE, "w", encoding="utf-8") as f:
            json.dump(ESP_STATE, f, ensure_ascii=False)
    except Exception:
        pass


def touch_esp(source):
    global ESP_SAVE_AT
    t = now()
    with ESP_LOCK:
        ESP_STATE["last_seen"] = t
        if source:
            ESP_STATE["source"] = source
        if t - ESP_SAVE_AT > 30:
            ESP_SAVE_AT = t
            save_esp()


def now():
    return time.time()


def normalize_ip(ip):
    return str(ip).strip()

def valid_ipv4(ip):
    try:
        ipaddress.IPv4Address(str(ip).strip())
        return True
    except Exception:
        return False

def known_miner(ip):
    with STATE_LOCK:
        return ip in STATE

def env_get(key):
    try:
        with open(ENV_FILE, "r", encoding="utf-8") as f:
            for line in f:
                line = line.rstrip("\n")
                if line.startswith(key + "="):
                    return line.split("=", 1)[1]
    except Exception:
        pass
    return os.environ.get(key, "")

def env_set(key, val):
    try:
        lines = []
        found = False
        if os.path.exists(ENV_FILE):
            with open(ENV_FILE, "r", encoding="utf-8") as f:
                for line in f:
                    if line.startswith(key + "="):
                        lines.append(key + "=" + str(val) + "\n")
                        found = True
                    else:
                        lines.append(line if line.endswith("\n") else line + "\n")
        if not found:
            lines.append(key + "=" + str(val) + "\n")
        with open(ENV_FILE, "w", encoding="utf-8") as f:
            f.writelines(lines)
        try:
            os.chmod(ENV_FILE, 0o600)
        except Exception:
            pass
        return True
    except Exception:
        return False

def env_remove(key):
    try:
        if not os.path.exists(ENV_FILE):
            return True
        lines = []
        with open(ENV_FILE, "r", encoding="utf-8") as f:
            for line in f:
                if line.startswith(key + "="):
                    continue
                lines.append(line)
        with open(ENV_FILE, "w", encoding="utf-8") as f:
            f.writelines(lines)
        return True
    except Exception:
        return False

def esp_token_ok():
    sent = request.headers.get("X-ESP-Token", "")
    try:
        return bool(ESP_TOKEN) and hmac.compare_digest(str(sent), ESP_TOKEN)
    except Exception:
        return False


def send_cmd(ip, obj, timeout=3):
    try:
        s = socket.socket()
        s.settimeout(timeout)
        s.connect((ip, 4028))
        s.sendall((json.dumps(obj) + "\n").encode())
        data = b""
        while True:
            try:
                c = s.recv(4096)
                if not c:
                    break
                data += c
            except socket.timeout:
                break
        s.close()
        if not data:
            return None
        txt = data.decode(errors="replace").strip()
        depth = 0
        start = None
        for i, ch in enumerate(txt):
            if ch == "{":
                if start is None:
                    start = i
                depth += 1
            elif ch == "}":
                depth -= 1
                if depth == 0 and start is not None:
                    return json.loads(txt[start:i + 1])
        return json.loads(txt.split("\n")[0])
    except socket.timeout:
        return {"_error": "timeout", "_reason": "timeout"}
    except OSError as e:
        reason = {113: "no-route", 110: "timeout", 111: "refused", 101: "unreachable"}.get(e.errno, "error")
        return {"_error": (e.strerror or str(e)), "_reason": reason, "_errno": e.errno}
    except Exception as e:
        return {"_error": str(e), "_reason": "error"}


def crypt_md5(salt, password):
    try:
        out = subprocess.check_output(["openssl", "passwd", "-1", "-salt", salt, password], text=True, stderr=subprocess.DEVNULL).strip()
        return out.split("$")[-1]
    except Exception:
        return hashlib.md5((salt + password).encode()).hexdigest()


def get_token(ip):
    r = send_cmd(ip, {"cmd": "get_token"})
    msg = r.get("Msg") if isinstance(r, dict) else None
    if isinstance(msg, dict) and "salt" in msg:
        return msg.get("time"), msg.get("salt"), msg.get("newsalt")
    if isinstance(r, dict) and "salt" in r:
        return r.get("time"), r.get("salt"), r.get("newsalt")
    return None, None, None


def calc_token(password, salt, newsalt, timev):
    key = crypt_md5(salt, password)
    return crypt_md5(newsalt, key + (timev or "")[-4:])


WRITE_OK_FA = {
    "restart": "ریستارت cgminer از پنل فرستاده شد",
    "reboot": "ریبوت کامل از پنل فرستاده شد",
    "power_off": "خاموش کردن هش‌بورد از پنل فرستاده شد",
    "power_on": "روشن کردن هش‌بورد از پنل فرستاده شد",
}

WRITE_ERR_FA = {
    14: "ماینر این فرمان را نمی‌شناسد (نسخهٔ فریم‌ور).",
    45: "ماینر اجازهٔ نوشتن نمی‌دهد. در WhatsMinerTool گزینهٔ Miner API Switch را فعال کن و رمز پیش‌فرض admin را عوض کن.",
    132: "ماینر فرمان را رد کرد.",
    135: "توکن رد شد. رمز ادمین ماینر با MINER_PASSWORD در تنظیمات پنل یکی نیست.",
    136: "توکن ماینر مصرف شده است؛ دوباره تلاش کن.",
}


def explain_write(r):
    if isinstance(r, dict) and r.get("STATUS") == "E":
        why = WRITE_ERR_FA.get(r.get("Code"))
        if why:
            r = dict(r)
            r["_fa"] = why
    return r

def log_action(ip, action, r):
    failed = isinstance(r, dict) and r.get("STATUS") == "E"
    if failed:
        why = WRITE_ERR_FA.get(r.get("Code")) or r.get("Msg") or "فرمان رد شد"
        add_event(ip, action, "%s (ناموفق: %s)" % (WRITE_OK_FA.get(action, action), why), ok=False)
    else:
        add_event(ip, action, WRITE_OK_FA.get(action, action), ok=True)


def write_cmd(ip, cmd, password, extra=None):
    if not password:
        return {"STATUS": "E", "Code": 132, "Msg": "MINER_PASSWORD not set",
                "_fa": "رمز ادمین ماینر در تنظیمات پنل تنظیم نشده است (MINER_PASSWORD)."}
    timev, salt, newsalt = get_token(ip)
    if not salt:
        return {"STATUS": "E", "Code": 132, "Msg": "no token"}
    token = calc_token(password, salt, newsalt, timev)
    payload = {"cmd": cmd, "token": token, "time": timev}
    if extra:
        payload.update(extra)
    return send_cmd(ip, payload)


def analyze_and_alert(ip, payload):
    issues = []
    summary = payload.get("summary") or {}
    pools = payload.get("pools") or []
    edevs = payload.get("edevs") or []
    errors = payload.get("errors")

    # hashrate
    hr = None
    if isinstance(summary, dict):
        hr = summary.get("hash-realtime") or summary.get("hash-average") or summary.get("hash-1min")
        # old api may store in SUMMARY list
    if isinstance(summary, list) and summary:
        s = summary[0]
        hr = s.get("MHS 5s") or s.get("MHS av")
        if hr is not None:
            hr = hr / 1e6  # MHS -> TH/s approx

    if hr is not None and float(hr) <= 0:
        issues.append("هشریت صفر یا نامعتبر")

    # temperature
    temps = []
    if isinstance(edevs, list):
        for d in edevs:
            if isinstance(d, dict):
                for k in ("chip-temp-max", "Chip Temp Max", "Temperature"):
                    if k in d:
                        try:
                            temps.append(float(d[k]))
                        except Exception:
                            pass
    if isinstance(summary, dict):
        for k in ("chip-temp-max",):
            if k in summary:
                try:
                    temps.append(float(summary[k]))
                except Exception:
                    pass
    if temps and max(temps) >= 95:
        issues.append(f"دمای بالا: {max(temps):.1f}°C")

    # reject percent
    reject_vals = []
    if isinstance(pools, list):
        for p in pools:
            if isinstance(p, dict):
                for k in ("reject-percent", "Pool Rejected%", "reject_rate"):
                    if k in p:
                        try:
                            reject_vals.append(float(p[k]))
                        except Exception:
                            pass
    if reject_vals and max(reject_vals) >= 5:
        issues.append(f"درصد رد بالا: {max(reject_vals):.2f}%")

    # pools active
    if isinstance(pools, list) and pools:
        active = any((isinstance(p, dict) and (p.get("stratum-active") is True or str(p.get("Stratum Active", "")).lower() == "true" or str(p.get("Status", "")).lower() == "alive")) for p in pools)
        if not active:
            issues.append("هیچ Pool فعالی نیست")

    # errors
    if errors:
        issues.append(f"خطا: {str(errors)[:200]}")

    if not issues:
        return

    key = ip + "|" + "|".join(sorted(issues))
    last = LAST_ALERT.get(key, 0)
    if now() - last < ALERT_COOLDOWN:
        return
    LAST_ALERT[key] = now()

    if TELEGRAM_TOKEN and TELEGRAM_CHAT:
        msg = f"⚠️ ماینر {ip}\n" + "\n".join(f"- {i}" for i in issues)
        try:
            requests.post(
                f"https://api.telegram.org/bot{TELEGRAM_TOKEN}/sendMessage",
                json={"chat_id": TELEGRAM_CHAT, "text": msg},
                timeout=10,
            )
        except Exception:
            pass
    webhooks.send_event_async("miner.alert", {"ip": ip, "issues": issues, "time": now()})


LOGIN_MAX_FAILS = 5
LOGIN_LOCK_SECONDS = 300
LOGIN_FAIL_WINDOW = 600
LOGIN_STATE = {}
LOGIN_LOCK = threading.Lock()


def verify_password(password):
    password = "" if password is None else str(password)
    if PANEL_PASSWORD_HASH:
        try:
            return check_password_hash(PANEL_PASSWORD_HASH, password)
        except Exception:
            return False
    try:
        return hmac.compare_digest(password, PANEL_PASSWORD)
    except Exception:
        return False


def verify_login(user, password):
    user = "" if user is None else str(user)
    try:
        user_ok = hmac.compare_digest(user, PANEL_USER)
    except Exception:
        user_ok = False
    pass_ok = verify_password(password)
    return bool(user_ok and pass_ok)


def login_blocked_for(ip):
    with LOGIN_LOCK:
        st = LOGIN_STATE.get(ip)
        if not st:
            return 0
        t = time.time()
        if st.get("until", 0) > t:
            return int(st["until"] - t) + 1
        if t - st.get("last", 0) > LOGIN_FAIL_WINDOW:
            LOGIN_STATE.pop(ip, None)
        return 0


def login_failed(ip):
    with LOGIN_LOCK:
        t = time.time()
        st = LOGIN_STATE.get(ip, {"count": 0, "until": 0, "last": 0})
        if t - st.get("last", 0) > LOGIN_FAIL_WINDOW:
            st = {"count": 0, "until": 0, "last": 0}
        st["count"] = int(st.get("count", 0)) + 1
        st["last"] = t
        if st["count"] >= LOGIN_MAX_FAILS:
            st["until"] = t + LOGIN_LOCK_SECONDS
            st["count"] = 0
        LOGIN_STATE[ip] = st


def login_succeeded(ip):
    with LOGIN_LOCK:
        LOGIN_STATE.pop(ip, None)


def csrf_token():
    tok = session.get("csrf")
    if not tok:
        tok = secrets.token_urlsafe(24)
        session["csrf"] = tok
    return tok


def check_csrf():
    tok = session.get("csrf") or ""
    sent = request.form.get("csrf") or request.headers.get("X-CSRF-Token") or ""
    try:
        return bool(tok) and hmac.compare_digest(str(tok), str(sent))
    except Exception:
        return False


def is_authed():
    try:
        return hmac.compare_digest(str(session.get("auth", "")), AUTH_VERSION)
    except Exception:
        return False


@app.before_request
def panel_guard():
    path = request.path
    # ESP8266 endpoints need the shared ESP token in X-ESP-Token header
    if path in ("/api/report", "/api/esp") and request.method == "POST":
        if esp_token_ok():
            return None
        return jsonify({"ok": False, "error": "forbidden"}), 403
    if path == "/api/esp/command":
        if esp_token_ok():
            return None
        return jsonify({"ok": False, "error": "forbidden"}), 403
    if path == PANEL_PATH + "/login":
        return None
    if path.startswith("/static/"):
        return None
    if is_authed():
        if request.method in ("POST", "PUT", "PATCH", "DELETE") and not check_csrf():
            return jsonify({"ok": False, "error": "csrf"}), 403
        return None
    if path.startswith("/api/"):
        return jsonify({"ok": False, "error": "unauthorized"}), 401
    if path == PANEL_PATH or path.startswith(PANEL_PATH + "/"):
        return redirect(PANEL_PATH + "/login")
    # Never reveal the panel path for unknown URLs such as "/"
    return ("Not Found", 404)


@app.after_request
def security_headers(resp):
    resp.headers.setdefault("X-Content-Type-Options", "nosniff")
    resp.headers.setdefault("X-Frame-Options", "DENY")
    resp.headers.setdefault("Referrer-Policy", "no-referrer")
    resp.headers.setdefault("Permissions-Policy", "geolocation=(), microphone=(), camera=()")
    resp.headers.setdefault(
        "Content-Security-Policy",
        "default-src 'self'; img-src 'self' data:; style-src 'self' 'unsafe-inline'; "
        "script-src 'self' 'unsafe-inline'; font-src 'self'; connect-src 'self'; "
        "frame-ancestors 'none'; base-uri 'self'; form-action 'self'",
    )
    if not request.path.startswith("/static/"):
        resp.headers["Cache-Control"] = "no-store"
    if env_get("SSL_CERT"):
        resp.headers.setdefault("Strict-Transport-Security", "max-age=31536000; includeSubDomains")
    return resp


@app.route("/api/report", methods=["POST"])
def report():
    data = request.get_json(silent=True)
    if not isinstance(data, dict):
        return jsonify({"ok": False, "error": "invalid json"}), 400
    ip = normalize_ip(data.get("ip") or data.get("miner_ip") or request.remote_addr)
    if not valid_ipv4(ip):
        return jsonify({"ok": False, "error": "invalid ip"}), 400
    data["ip"] = ip
    data["received_at"] = now()
    touch_esp(request.remote_addr)
    new_elapsed = _payload_elapsed(data) if not data.get("offline") else None
    prev_elapsed = None
    with STATE_LOCK:
        prev_elapsed = _payload_elapsed(STATE.get(ip) or {}) if ip in STATE else None
        STATE[ip] = data
        save_state()
    if prev_elapsed is not None and new_elapsed is not None and new_elapsed < prev_elapsed - 5:
        add_event(ip, "auto", "آپ‌تایم ماینر از %d به %d ثانیه رسید؛ ریستارت تشخیص داده شد" % (prev_elapsed, new_elapsed))
    threading.Thread(target=analyze_and_alert, args=(ip, data), daemon=True).start()
    return jsonify({"ok": True})


@app.route("/api/miners", methods=["GET"])
def miners():
    with STATE_LOCK:
        out = []
        for ip, d in STATE.items():
            summary = d.get("summary") or {}
            if isinstance(summary, list):
                summary = summary[0] if summary else {}
            if not isinstance(summary, dict):
                summary = {}

            # auto-detect old/new api fields
            def g(*keys):
                for k in keys:
                    if isinstance(summary, dict) and k in summary and summary.get(k) is not None:
                        return summary.get(k)
                return None

            edevs = d.get("edevs") or d.get("DEVS") or []
            if not isinstance(edevs, list):
                edevs = []

            chip_temps = []
            for e in edevs:
                if not isinstance(e, dict):
                    continue
                t = None
                for k in ("chip-temp-max", "chip-temp-avg", "Temperature", "temp", "chip_temp_max"):
                    if k in e and e.get(k) is not None:
                        t = e.get(k)
                        break
                try:
                    chip_temps.append(float(t) if t is not None else None)
                except (TypeError, ValueError):
                    chip_temps.append(None)
            valid_temps = [t for t in chip_temps if t is not None and t > 0]
            # fallback to board-temperature / summary chip temps if all zero
            if not valid_temps:
                bt = summary.get("board-temperature")
                if isinstance(bt, list):
                    for t in bt:
                        try:
                            if float(t) > 0:
                                valid_temps.append(float(t))
                        except (TypeError, ValueError):
                            pass
                for k in ("chip-temp-max", "chip-temp-avg", "chip_temp_max"):
                    v = summary.get(k)
                    try:
                        if v is not None and float(v) > 0:
                            valid_temps.append(float(v))
                    except (TypeError, ValueError):
                        pass
            temp = max(valid_temps) if valid_temps else None
            if temp is None:
                nz = [t for t in chip_temps if t is not None]
                if nz:
                    temp = max(nz)

            # display temps: if all chip temps are zero/invalid, use board-temperature
            if not any((t is not None and t > 0) for t in chip_temps):
                bt = summary.get("board-temperature")
                if isinstance(bt, list) and bt:
                    new_ct = []
                    for t in bt:
                        try:
                            new_ct.append(float(t))
                        except (TypeError, ValueError):
                            new_ct.append(None)
                    if any((t is not None and t > 0) for t in new_ct):
                        chip_temps = new_ct

            # hashrate
            hr = g("hash-realtime", "hash-average", "hash-1min", "hash-15min")
            if hr is None:
                # old api MHS fields (MH/s) -> TH/s
                for k in ("MHS 5s", "MHS 1m", "MHS av", "MHS 5m"):
                    v = summary.get(k)
                    if v is not None:
                        try:
                            hr = float(v) / 1000.0  # MH/s -> TH/s approx (1000 MH/s = 1 TH/s? actually 1000000 MH/s=1TH/s; old MHS is MH/s, divide by 1e6)
                            # correct conversion:
                            hr = float(v) / 1000000.0
                            break
                        except (TypeError, ValueError):
                            pass
            try:
                hashrate = f"{float(hr):.2f} TH/s" if hr is not None else "-"
            except (TypeError, ValueError):
                hashrate = str(hr) if hr is not None else "-"

            # power
            power = g("power-realtime", "power-5min", "power", "Power")
            if power is None:
                # old: maybe in devs? skip
                power = None
            try:
                power = int(float(power)) if power is not None else None
            except (TypeError, ValueError):
                pass

            elapsed = g("elapsed", "Elapsed")
            try:
                elapsed = int(float(elapsed)) if elapsed is not None else None
            except (TypeError, ValueError):
                pass

            pools_raw = d.get("pools") or d.get("POOLS") or []
            pools = []
            for p in pools_raw if isinstance(pools_raw, list) else []:
                if isinstance(p, dict):
                    url = p.get("url") or p.get("URL")
                    user = p.get("account") or p.get("User") or p.get("user") or p.get("worker")
                    status = p.get("status") or p.get("Status")
                    pools.append({
                        "url": url,
                        "user": user,
                        "status": status,
                    })
            worker_name = None
            if pools and pools[0].get("user"):
                worker_name = pools[0]["user"]
            if not worker_name:
                worker_name = ip

            # extract device errors (new api: device_info.error-code)
            error_entries = []
            device_info = d.get("device_info")
            if isinstance(device_info, dict):
                ec = device_info.get("error-code")
                if isinstance(ec, list):
                    for e in ec:
                        if isinstance(e, dict):
                            code = None
                            time_val = None
                            for k, v in e.items():
                                kl = str(k).lower()
                                if kl in ("reason", "cause", "msg", "description"):
                                    continue
                                if kl in ("timestamp", "time", "when", "date"):
                                    time_val = v
                                    continue
                                code = k
                                if time_val is None:
                                    time_val = v
                            reason = e.get("reason") or e.get("cause") or e.get("msg") or e.get("description") or ""
                            error_entries.append({"code": code, "cause": reason, "time": time_val})
            # fallback: old api errors
            if not error_entries:
                old_errs = d.get("errors")
                if isinstance(old_errs, dict):
                    # may be wrapped in Msg
                    if isinstance(old_errs.get("Msg"), dict):
                        old_errs = old_errs["Msg"]
                    ec = old_errs.get("error_code") or old_errs.get("error-code") or old_errs.get("errorcode")
                    if isinstance(ec, list):
                        for e in ec:
                            if isinstance(e, dict):
                                for k, v in e.items():
                                    if str(k).lower() in ("reason", "cause", "msg"):
                                        continue
                                    error_entries.append({"code": k, "cause": "", "time": v})
                    elif isinstance(ec, dict):
                        for k, v in ec.items():
                            error_entries.append({"code": k, "cause": "", "time": v})

            received_at = d.get("received_at", 0)
            offline = bool(d.get("offline", False))
            if time.time() - float(received_at or 0) > 60:
                offline = True
            out.append({
                "ip": ip,
                "worker_name": worker_name,
                "version": {},
                "summary": {
                    "online": (not offline),
                    "temp": temp,
                    "chip_temps": chip_temps,
                    "hashrate": hashrate,
                    "power": power,
                    "elapsed": elapsed,
                },
                "pools": pools,
                "status": {"mineroff": "false"},
                "last_update": received_at,
                "online": (not offline),
                "error": d.get("error"),
                "error_reason": None,
                "errors": error_entries,
            })
        out.sort(key=lambda x: x["ip"])
    return jsonify(out)


@app.route("/api/miner/<ip>/restart", methods=["POST"])
def api_restart(ip):
    ip = normalize_ip(ip)
    if not valid_ipv4(ip) or not known_miner(ip):
        return jsonify({"ok": False, "error": "unknown miner"}), 404
    r = write_cmd(ip, "restart_btminer", MINER_PASSWORD)
    log_action(ip, "restart", r)
    return jsonify({"result": explain_write(r)})


@app.route("/api/miner/<ip>/reboot", methods=["POST"])
def api_reboot(ip):
    ip = normalize_ip(ip)
    if not valid_ipv4(ip) or not known_miner(ip):
        return jsonify({"ok": False, "error": "unknown miner"}), 404
    r = write_cmd(ip, "reboot", MINER_PASSWORD)
    log_action(ip, "reboot", r)
    return jsonify({"result": explain_write(r)})


@app.route("/api/miner/<ip>/power_off", methods=["POST"])
def api_power_off(ip):
    ip = normalize_ip(ip)
    if not valid_ipv4(ip) or not known_miner(ip):
        return jsonify({"ok": False, "error": "unknown miner"}), 404
    r = write_cmd(ip, "power_off", MINER_PASSWORD)
    log_action(ip, "power_off", r)
    return jsonify({"result": explain_write(r)})


@app.route("/api/miner/<ip>/power_on", methods=["POST"])
def api_power_on(ip):
    ip = normalize_ip(ip)
    if not valid_ipv4(ip) or not known_miner(ip):
        return jsonify({"ok": False, "error": "unknown miner"}), 404
    r = write_cmd(ip, "power_on", MINER_PASSWORD)
    log_action(ip, "power_on", r)
    return jsonify({"result": explain_write(r)})


@app.route("/api/miner/<ip>/pools", methods=["POST"])
def api_pools(ip):
    ip = normalize_ip(ip)
    if not valid_ipv4(ip) or not known_miner(ip):
        return jsonify({"ok": False, "error": "unknown miner"}), 404
    body = request.get_json(silent=True) or {}
    pools = body.get("pools", [])
    extra = {}
    for i, p in enumerate(pools[:3], start=1):
        if not isinstance(p, dict):
            continue
        extra[f"pool{i}"] = p.get("url", "")
        extra[f"worker{i}"] = p.get("user", "")
        extra[f"passwd{i}"] = p.get("pass", "")
    r = write_cmd(ip, "update_pools", MINER_PASSWORD, extra)
    return jsonify({"result": explain_write(r)})


@app.route("/api/refresh", methods=["POST"])
def api_refresh():
    with REFRESH_LOCK:
        REFRESH["seq"] += 1
        REFRESH["requested_at"] = now()
        seq = REFRESH["seq"]
    return jsonify({"ok": True, "seq": seq})


@app.route("/api/refresh/status", methods=["GET"])
def api_refresh_status():
    try:
        seq = int(request.args.get("seq", "0"))
    except (TypeError, ValueError):
        return jsonify({"ok": False, "error": "invalid seq"}), 400
    with REFRESH_LOCK:
        done = seq > 0 and REFRESH["done_seq"] >= seq
        return jsonify({
            "ok": True,
            "seq": seq,
            "done": done,
            "requested_at": REFRESH["requested_at"],
            "done_at": REFRESH["done_at"] if done else 0,
        })


@app.route("/api/esp/command", methods=["GET", "POST"])
def esp_command():
    ack = request.args.get("ack")
    if ack is None:
        body = request.get_json(silent=True) or {}
        ack = body.get("ack")
    with REFRESH_LOCK:
        if ack is not None:
            try:
                ack_n = int(ack)
                if ack_n > REFRESH["done_seq"]:
                    REFRESH["done_seq"] = ack_n
                    REFRESH["done_at"] = now()
            except (TypeError, ValueError):
                pass
        pending = REFRESH["seq"] if REFRESH["seq"] > REFRESH["done_seq"] else 0
    return jsonify({"refresh_seq": pending})


@app.route("/api/esp", methods=["POST"])
def esp_report():
    data = request.get_json(silent=True)
    if not isinstance(data, dict):
        return jsonify({"ok": False, "error": "invalid json"}), 400
    info = data.get("info") if isinstance(data.get("info"), dict) else data
    clean = {}
    for k, v in info.items():
        if len(clean) >= 60:
            break
        key = str(k)[:40]
        if isinstance(v, str):
            clean[key] = v[:200]
        elif isinstance(v, (int, float, bool)):
            clean[key] = v
    with ESP_LOCK:
        ESP_STATE["info"] = clean
        ESP_STATE["last_seen"] = now()
        ESP_STATE["source"] = request.remote_addr
        save_esp()
    # ESP scans the whole subnet; drop cards that belong to an old subnet.
    subnet = clean.get("subnet")
    if isinstance(subnet, str) and subnet.count(".") == 3 and subnet.endswith("."):
        removed = False
        with STATE_LOCK:
            for key in list(STATE.keys()):
                if not str(key).startswith(subnet):
                    del STATE[key]
                    removed = True
            if removed:
                save_state()
    return jsonify({"ok": True})


@app.route("/api/miner_events", methods=["GET"])
def miner_events():
    with EVENTS_LOCK:
        items = list(EVENTS)
    items.reverse()
    return jsonify({"count": len(items), "events": items})


@app.route("/api/miner_events/clear", methods=["POST"])
def miner_events_clear():
    with EVENTS_LOCK:
        EVENTS.clear()
        save_events()
    return jsonify({"ok": True})


@app.route("/api/esp", methods=["GET"])
def esp_info():
    with ESP_LOCK:
        info = dict(ESP_STATE.get("info") or {})
        last_seen = ESP_STATE.get("last_seen") or 0
        source = ESP_STATE.get("source")
    online = bool(last_seen) and (now() - float(last_seen or 0) <= 60)
    return jsonify({"online": online, "last_seen": last_seen, "source": source, "info": info})


@app.route(PANEL_PATH + "/login", methods=["GET", "POST"])
def login_page():
    if request.method == "GET":
        if is_authed():
            return redirect(PANEL_PATH + "/")
        return render_template("login.html", error="", username="", csrf=csrf_token())

    ip = request.remote_addr or "unknown"
    username = request.form.get("username", "").strip()
    password = request.form.get("password", "")
    status = 401
    error = "یوزر یا رمز اشتباه است."
    if not check_csrf():
        error = "نشست منقضی شد. صفحه را دوباره باز کن."
        status = 400
    else:
        wait = login_blocked_for(ip)
        if wait > 0:
            error = "تلاش‌های ناموفق زیاد بود. %d دقیقه دیگر دوباره تلاش کن." % ((wait + 59) // 60)
            status = 429
        elif verify_login(username, password):
            login_succeeded(ip)
            session.clear()
            session["auth"] = AUTH_VERSION
            session.permanent = True
            session["csrf"] = secrets.token_urlsafe(24)
            return redirect(PANEL_PATH + "/")
        else:
            login_failed(ip)
            time.sleep(0.3)
    return render_template("login.html", error=error, username=username, csrf=csrf_token()), status


@app.route(PANEL_PATH + "/logout", methods=["POST"])
def logout():
    session.clear()
    return redirect(PANEL_PATH + "/login")


@app.route(PANEL_PATH, methods=["GET"])
@app.route(PANEL_PATH + "/", methods=["GET"])
def panel():
    return render_template("index.html", csrf=csrf_token())


@app.route("/", methods=["GET"])
def root():
    return ("Not Found", 404)


@app.errorhandler(413)
def too_large(_e):
    return jsonify({"ok": False, "error": "too large"}), 413



@app.route("/api/manage/info", methods=["GET"])
def api_manage_info():
    token = env_get("ESP_TOKEN")
    if not token:
        try:
            with open(os.path.join(DATA_DIR, "esp_token"), "r", encoding="utf-8") as f:
                token = f.read().strip()
        except Exception:
            token = ""
    port = env_get("MINER_PORT") or "2727"
    try:
        ip = request.host
    except Exception:
        ip = "SERVER_IP"
    ssl_ident = env_get("SSL_IDENT")
    proto = "https" if env_get("SSL_CERT") else "http"
    panel_url = "%s://%s/m1191/" % (proto, ip)
    return jsonify({
        "panel_user": env_get("PANEL_USER") or "admin",
        "miner_password": env_get("MINER_PASSWORD") or "admin",
        "port": port,
        "esp_token": token,
        "esp_wifi_ssid": env_get("ESP_WIFI_SSID"),
        "esp_wifi_pass": env_get("ESP_WIFI_PASS"),
        "ssl_ident": ssl_ident,
        "ssl_enabled": bool(env_get("SSL_CERT")),
        "panel_url": panel_url,
    })


@app.route("/api/manage/status", methods=["GET"])
def api_manage_status():
    try:
        r = subprocess.run(["systemctl", "--no-pager", "--full", "status", "miner-monitor.service"],
                           capture_output=True, text=True, timeout=10)
        return jsonify({"ok": True, "output": (r.stdout or "") + (r.stderr or "")})
    except Exception as e:
        return jsonify({"ok": False, "error": str(e)}), 500


@app.route("/api/manage/logs", methods=["GET"])
def api_manage_logs():
    try:
        r = subprocess.run(["journalctl", "-u", "miner-monitor.service", "-n", "60", "--no-pager"],
                           capture_output=True, text=True, timeout=15)
        return jsonify({"ok": True, "output": (r.stdout or "") + (r.stderr or "")})
    except Exception as e:
        return jsonify({"ok": False, "error": str(e)}), 500


@app.route("/api/manage/restart", methods=["POST"])
def api_manage_restart():
    try:
        subprocess.run(["systemctl", "restart", "miner-monitor.service"], check=False, timeout=20)
        return jsonify({"ok": True})
    except Exception as e:
        return jsonify({"ok": False, "error": str(e)}), 500


@app.route("/api/manage/username", methods=["POST"])
def api_manage_username():
    body = request.get_json(silent=True) or {}
    new = str(body.get("username", "")).strip()
    if not new:
        return jsonify({"ok": False, "error": "empty"}), 400
    env_set("PANEL_USER", new)
    subprocess.run(["systemctl", "restart", "miner-monitor.service"], check=False, timeout=20)
    return jsonify({"ok": True})


@app.route("/api/manage/panel_password", methods=["POST"])
def api_manage_panel_password():
    body = request.get_json(silent=True) or {}
    new = body.get("password")
    if body.get("auto") or not new:
        new = secrets.token_hex(6)
    from werkzeug.security import generate_password_hash
    h = generate_password_hash(str(new), method="pbkdf2:sha256")
    env_set("PANEL_PASSWORD_HASH", h)
    env_remove("PANEL_PASSWORD")
    subprocess.run(["systemctl", "restart", "miner-monitor.service"], check=False, timeout=20)
    return jsonify({"ok": True, "password": new})


@app.route("/api/manage/miner_password", methods=["POST"])
def api_manage_miner_password():
    body = request.get_json(silent=True) or {}
    new = str(body.get("password", "")).strip()
    if not new:
        return jsonify({"ok": False, "error": "empty"}), 400
    env_set("MINER_PASSWORD", new)
    subprocess.run(["systemctl", "restart", "miner-monitor.service"], check=False, timeout=20)
    return jsonify({"ok": True})


@app.route("/api/manage/port", methods=["POST"])
def api_manage_port():
    body = request.get_json(silent=True) or {}
    new = str(body.get("port", "")).strip()
    if not new.isdigit():
        return jsonify({"ok": False, "error": "invalid port"}), 400
    env_set("MINER_PORT", new)
    subprocess.run(["systemctl", "restart", "miner-monitor.service"], check=False, timeout=20)
    return jsonify({"ok": True})


@app.route("/api/manage/telegram", methods=["POST"])
def api_manage_telegram():
    body = request.get_json(silent=True) or {}
    token = body.get("token")
    chat = body.get("chat")
    if token is not None:
        env_set("TELEGRAM_BOT_TOKEN", str(token).strip())
    if chat is not None:
        env_set("TELEGRAM_CHAT_ID", str(chat).strip())
    subprocess.run(["systemctl", "restart", "miner-monitor.service"], check=False, timeout=20)
    return jsonify({"ok": True})


@app.route("/api/manage/esp_wifi", methods=["POST"])
def api_manage_esp_wifi():
    body = request.get_json(silent=True) or {}
    if "ssid" in body:
        env_set("ESP_WIFI_SSID", str(body.get("ssid", "")).strip())
    if "pass" in body:
        env_set("ESP_WIFI_PASS", str(body.get("pass", "")).strip())
    return jsonify({"ok": True})


@app.route("/api/manage/esp_token", methods=["GET"])
def api_manage_esp_token():
    token = env_get("ESP_TOKEN")
    if not token:
        try:
            with open(os.path.join(DATA_DIR, "esp_token"), "r", encoding="utf-8") as f:
                token = f.read().strip()
        except Exception:
            token = ""
    return jsonify({"ok": True, "token": token})


@app.route("/api/manage/uninstall", methods=["POST"])
def api_manage_uninstall():
    body = request.get_json(silent=True) or {}
    if body.get("confirm") != "DELETE":
        return jsonify({"ok": False, "error": "confirm required"}), 400
    try:
        subprocess.Popen(["/usr/local/bin/miner-monitor", "uninstall", "--yes"],
                         stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=True)
    except Exception as e:
        return jsonify({"ok": False, "error": str(e)}), 500
    return jsonify({"ok": True})



@app.route("/api/manage/ssl_issue", methods=["POST"])
def api_manage_ssl_issue():
    body = request.get_json(silent=True) or {}
    typ = str(body.get("type", "")).strip().lower()
    ident = str(body.get("ident", "")).strip()
    email = str(body.get("email", "")).strip()
    if typ not in ("ip", "domain"):
        return jsonify({"ok": False, "error": "invalid type"}), 400
    if typ == "ip" and not ident:
        try:
            r = subprocess.run(["curl", "-fsSL", "--max-time", "10", "https://api.ipify.org"],
                               capture_output=True, text=True, timeout=15)
            ident = (r.stdout or "").strip()
        except Exception:
            ident = ""
        if not ident:
            try:
                r = subprocess.run(["curl", "-fsSL", "--max-time", "10", "https://ifconfig.me"],
                                   capture_output=True, text=True, timeout=15)
                ident = (r.stdout or "").strip()
            except Exception:
                ident = ""
    if not ident:
        return jsonify({"ok": False, "error": "empty ident"}), 400
    if typ == "ip":
        if not valid_ipv4(ident):
            return jsonify({"ok": False, "error": "invalid ip"}), 400
    else:
        if " " in ident or "/" in ident:
            return jsonify({"ok": False, "error": "invalid domain"}), 400
    acme = "/root/.acme.sh/acme.sh"
    if not os.path.exists(acme):
        try:
            if email:
                subprocess.run(["bash", "-c", "curl -fsSL https://get.acme.sh | sh -s email=%s" % email],
                               check=False, timeout=120, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            else:
                subprocess.run(["bash", "-c", "curl -fsSL https://get.acme.sh | sh"],
                               check=False, timeout=120, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        except Exception:
            pass
    if not os.path.exists(acme):
        return jsonify({"ok": False, "error": "acme.sh not installed"}), 500
    os.makedirs("/etc/miner-monitor/ssl", exist_ok=True)
    if typ == "ip":
        cmd = [acme, "--issue", "--server", "letsencrypt", "-d", ident, "--standalone",
               "--certificate-profile", "shortlived", "--days", "5", "-k", "2048"]
    else:
        cmd = [acme, "--issue", "-d", ident, "--standalone", "-k", "2048"]
    try:
        r = subprocess.run(cmd, capture_output=True, text=True, timeout=300)
        if r.returncode != 0:
            return jsonify({"ok": False, "error": "issue failed",
                            "output": (r.stdout or "") + (r.stderr or "")}), 500
    except Exception as e:
        return jsonify({"ok": False, "error": str(e)}), 500
    try:
        subprocess.run([acme, "--install-cert", "-d", ident,
                        "--fullchain-file", "/etc/miner-monitor/ssl/fullchain.pem",
                        "--key-file", "/etc/miner-monitor/ssl/privkey.pem",
                        "--reloadcmd", "systemctl restart miner-monitor.service"],
                       check=False, timeout=120)
    except Exception:
        pass
    if not (os.path.exists("/etc/miner-monitor/ssl/fullchain.pem") and os.path.exists("/etc/miner-monitor/ssl/privkey.pem")):
        return jsonify({"ok": False, "error": "cert install failed"}), 500
    env_set("SSL_CERT", "/etc/miner-monitor/ssl/fullchain.pem")
    env_set("SSL_KEY", "/etc/miner-monitor/ssl/privkey.pem")
    env_set("SSL_IDENT", ident)
    env_set("PANEL_COOKIE_SECURE", "1")
    # Auto-renewal cron
    try:
        if typ == "ip":
            cron_body = "# Auto-renew SSL certificate for miner-monitor (IP, every 5 days)\n0 3 */5 * * root /root/.acme.sh/acme.sh --renew -d %s --force >/dev/null 2>&1 && systemctl restart miner-monitor.service\n" % ident
        else:
            cron_body = "# Auto-renew SSL certificate for miner-monitor (domain, every 30 days)\n0 3 1,31 * * root /root/.acme.sh/acme.sh --renew -d %s --force >/dev/null 2>&1 && systemctl restart miner-monitor.service\n" % ident
        with open("/etc/cron.d/miner-monitor-ssl", "w", encoding="utf-8") as _f:
            _f.write(cron_body)
        try:
            os.chmod("/etc/cron.d/miner-monitor-ssl", 0o644)
        except Exception:
            pass
    except Exception:
        pass
    try:
        subprocess.Popen(["systemctl", "restart", "miner-monitor.service"],
                         stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=True)
    except Exception:
        pass
    return jsonify({"ok": True, "ident": ident})


@app.route("/api/manage/ssl_disable", methods=["POST"])
def api_manage_ssl_disable():
    env_set("SSL_CERT", "")
    env_set("SSL_KEY", "")
    env_set("SSL_IDENT", "")
    env_set("PANEL_COOKIE_SECURE", "0")
    try:
        os.remove("/etc/cron.d/miner-monitor-ssl")
    except Exception:
        pass
    try:
        subprocess.Popen(["systemctl", "restart", "miner-monitor.service"],
                         stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=True)
    except Exception:
        pass
    return jsonify({"ok": True})


def offline_watcher():
    while True:
        time.sleep(30)
        with STATE_LOCK:
            for ip, d in list(STATE.items()):
                ra = d.get("received_at", 0)
                if now() - ra > 60:
                    d["offline"] = True
                else:
                    d["offline"] = False
            save_state()


if __name__ == "__main__":
    load_state()
    load_esp()
    load_events()
    threading.Thread(target=offline_watcher, daemon=True).start()
    from werkzeug.serving import ThreadedWSGIServer, WSGIRequestHandler
    WSGIRequestHandler.server_version = "web"
    WSGIRequestHandler.sys_version = ""

    class DualWSGIRequestHandler(WSGIRequestHandler):
        def make_environ(self):
            env = super().make_environ()
            try:
                if isinstance(self.connection, ssl.SSLSocket):
                    env["wsgi.url_scheme"] = "https"
            except Exception:
                pass
            return env

    class DualProtocolServer(ThreadedWSGIServer):
        def __init__(self, host, port, app, ssl_context=None):
            super().__init__(host, port, app, handler=DualWSGIRequestHandler,
                            passthrough_errors=False, ssl_context=None)
            self._ssl_context = ssl_context
        def get_request(self):
            sock, addr = self.socket.accept()
            try:
                sock.settimeout(1.0)
                peeked = sock.recv(1, socket.MSG_PEEK)
            except Exception:
                peeked = b""
            if self._ssl_context is not None:
                if peeked == b"\x16":
                    try:
                        ssock = self._ssl_context.wrap_socket(sock, server_side=True)
                        return ssock, addr
                    except Exception:
                        try:
                            sock.close()
                        except Exception:
                            pass
                        raise
                # HTTPS is enabled: refuse plain HTTP so traffic stays encrypted.
                try:
                    sock.close()
                except Exception:
                    pass
                raise ConnectionAbortedError("plain http disabled")
            return sock, addr

    ssl_cert = env_get("SSL_CERT")
    ssl_key = env_get("SSL_KEY")
    ssl_ctx = None
    if ssl_cert and ssl_key and os.path.exists(ssl_cert) and os.path.exists(ssl_key):
        try:
            ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
            ctx.load_cert_chain(ssl_cert, ssl_key)
            ssl_ctx = ctx
        except Exception:
            ssl_ctx = None
    server = DualProtocolServer("0.0.0.0", PORT, app, ssl_context=ssl_ctx)
    try:
        server.serve_forever()
    finally:
        server.server_close()
