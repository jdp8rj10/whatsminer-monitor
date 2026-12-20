# -*- coding: utf-8 -*-
"""Outbound webhooks through Svix (Standard Webhooks signed, retries and logs by Svix)."""
import os
import secrets
import threading
import time

try:
    from svix.api import ApplicationIn, MessageIn, Svix
except Exception:  # Svix SDK is optional until it is installed
    ApplicationIn = MessageIn = Svix = None

APP_UID = "miner-monitor"
APP_NAME = "Miner Monitor"

_app_ready = False
_app_lock = threading.Lock()


def api_key():
    return os.environ.get("SVIX_API_KEY", "").strip()


def enabled():
    return bool(api_key()) and Svix is not None


def _send(event_type, payload, event_id=None):
    global _app_ready
    client = Svix(api_key())
    with _app_lock:
        if not _app_ready:
            client.application.get_or_create(ApplicationIn(name=APP_NAME, uid=APP_UID))
            _app_ready = True
    msg = MessageIn(
        event_type=str(event_type),
        payload=payload,
        event_id=event_id or ("evt-%d-%s" % (int(time.time() * 1000), secrets.token_hex(4))),
    )
    return client.message.create(APP_UID, msg)


def send_event(event_type, payload, event_id=None):
    """Send a signed webhook event through Svix. Never raises."""
    if not enabled():
        return None
    body = dict(payload or {})
    body.setdefault("type", event_type)
    try:
        return _send(event_type, body, event_id)
    except Exception as exc:
        print("svix webhook error: %s" % exc)
        return None


def send_event_async(event_type, payload, event_id=None):
    if not enabled():
        return
    threading.Thread(target=send_event, args=(event_type, payload, event_id), daemon=True).start()