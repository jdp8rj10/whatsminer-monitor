# -*- coding: utf-8 -*-
import json
import os
import threading
import time
from datetime import datetime

import requests
from flask import Flask, jsonify, render_template, request

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
DATA_DIR = os.environ.get("MINER_DATA_DIR", "/var/lib/miner-monitor")
DATA_FILE = os.path.join(DATA_DIR, "data.json")
os.makedirs(DATA_DIR, exist_ok=True)

app = Flask(__name__, template_folder=os.path.join(BASE_DIR, "templates"),
            static_folder=os.path.join(BASE_DIR, "static"))

# In-memory state: ip -> {payload, received_at}
STATE = {}
STATE_LOCK = threading.Lock()

TELEGRAM_TOKEN = os.environ.get("TELEGRAM_BOT_TOKEN", "").strip()
TELEGRAM_CHAT = os.environ.get("TELEGRAM_CHAT_ID", "").strip()
PORT = int(os.environ.get("MINER_PORT", "2727"))
PANEL_PATH = "/m1191"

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


def now():
    return time.time()


def normalize_ip(ip):
    return str(ip).strip()


def analyze_and_alert(ip, payload):
    if not TELEGRAM_TOKEN or not TELEGRAM_CHAT:
        return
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

    msg = f"⚠️ ماینر {ip}\n" + "\n".join(f"- {i}" for i in issues)
    try:
        requests.post(
            f"https://api.telegram.org/bot{TELEGRAM_TOKEN}/sendMessage",
            json={"chat_id": TELEGRAM_CHAT, "text": msg},
            timeout=10,
        )
    except Exception:
        pass


@app.route("/api/report", methods=["POST"])
def report():
    data = request.get_json(silent=True)
    if not isinstance(data, dict):
        return jsonify({"ok": False, "error": "invalid json"}), 400
    ip = normalize_ip(data.get("ip") or data.get("miner_ip") or request.remote_addr)
    data["ip"] = ip
    data["received_at"] = now()
    with STATE_LOCK:
        STATE[ip] = data
        save_state()
    threading.Thread(target=analyze_and_alert, args=(ip, data), daemon=True).start()
    return jsonify({"ok": True})


@app.route("/api/miners", methods=["GET"])
def miners():
    with STATE_LOCK:
        out = dict(STATE)
    return jsonify(out)


@app.route(PANEL_PATH, methods=["GET"])
@app.route(PANEL_PATH + "/", methods=["GET"])
def panel():
    return render_template("index.html")


@app.route("/", methods=["GET"])
def root():
    return ("Miner monitor running. Panel: " + PANEL_PATH + "/"), 200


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
    threading.Thread(target=offline_watcher, daemon=True).start()
    app.run(host="0.0.0.0", port=PORT, threaded=True)
