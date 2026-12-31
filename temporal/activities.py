"""Temporal activities: lazy wrappers around the existing server/app.py functions."""
import sys
from pathlib import Path

from temporalio import activity

SERVER_DIR = Path(__file__).resolve().parent.parent / "server"


def _server_app():
    # Import the Flask app only inside the activity body: it needs the app environment
    # and touches its data directory at import time.
    if str(SERVER_DIR) not in sys.path:
        sys.path.insert(0, str(SERVER_DIR))
    import app

    return app


@activity.defn
def verify_miner(ip: str) -> dict:
    app = _server_app()
    ip = app.normalize_ip(ip)
    if not app.valid_ipv4(ip) or not app.known_miner(ip):
        raise ValueError("unknown miner: %s" % ip)
    return {"ip": ip, "known": True}


@activity.defn
def send_miner_command(req: dict) -> dict:
    app = _server_app()
    ip = str(req.get("ip") or "")
    command = str(req.get("command") or "")
    reply = app.write_cmd(ip, command, app.MINER_PASSWORD)
    if not isinstance(reply, dict):
        raise RuntimeError("invalid reply from miner")
    # Never store tokens or salts in workflow results.
    reply = {k: v for k, v in reply.items() if str(k).lower() not in ("token", "salt", "newsalt")}
    if reply.get("_reason") in ("timeout", "no-route", "unreachable", "refused", "error"):
        raise RuntimeError("miner unreachable: %s" % (reply.get("_reason") or ""))
    if reply.get("Code") == 136:
        raise RuntimeError("miner token already used")
    return {
        "ip": ip,
        "command": command,
        "ok": not app.write_failed(reply),
        "status": reply.get("STATUS"),
        "code": reply.get("Code"),
        "reply": reply,
    }


@activity.defn
def record_miner_action(req: dict) -> dict:
    app = _server_app()
    ip = str(req.get("ip") or "")
    action = str(req.get("action") or "")
    reply = req.get("reply") if isinstance(req.get("reply"), dict) else {}
    app.log_action(ip, action, reply)
    return {
        "ip": ip,
        "action": action,
        "ok": not app.write_failed(reply),
        "message": app.write_error_text(reply),
        "result": app.explain_write(reply),
    }
