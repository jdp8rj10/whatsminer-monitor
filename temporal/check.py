"""Isolated retry test: real workflow, stand-in activities, no real miner or app calls."""
import asyncio
import os
import subprocess
import sys
from datetime import timedelta

try:
    import temporalio  # noqa: F401
except ImportError:
    _venv = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), ".venv")
    if os.path.normcase(os.path.abspath(sys.prefix)) != os.path.normcase(os.path.abspath(_venv)):
        _py = os.path.join(_venv, "Scripts" if os.name == "nt" else "bin",
                           "python.exe" if os.name == "nt" else "python")
        if os.path.exists(_py):
            if os.name == "nt":
                sys.exit(subprocess.call([_py] + sys.argv))
            os.execv(_py, [_py] + sys.argv)
    raise

from temporalio import activity
from temporalio.testing import WorkflowEnvironment
from temporalio.worker import Worker

import workflows

ATTEMPTS = {"send_miner_command": 0}


@activity.defn(name="verify_miner")
async def stand_in_verify_miner(ip: str) -> dict:
    return {"ip": ip, "known": True}


@activity.defn(name="send_miner_command")
async def stand_in_send_miner_command(req: dict) -> dict:
    ATTEMPTS["send_miner_command"] += 1
    if ATTEMPTS["send_miner_command"] == 1:
        raise RuntimeError("stand-in: miner timeout on first call")
    return {
        "ip": req.get("ip"),
        "command": req.get("command"),
        "ok": True,
        "status": "S",
        "code": None,
        "reply": {"STATUS": "S"},
    }


@activity.defn(name="record_miner_action")
async def stand_in_record_miner_action(req: dict) -> dict:
    return {
        "ip": req.get("ip"),
        "action": req.get("action"),
        "ok": True,
        "message": "",
        "result": {"STATUS": "S"},
    }


async def main():
    async with await WorkflowEnvironment.start_local(
        dev_server_download_version="v1.10.1",
        dev_server_startup_timeout=timedelta(minutes=1),
    ) as env:
        async with Worker(
            env.client,
            task_queue=workflows.TASK_QUEUE,
            workflows=[workflows.MinerCommandWorkflow],
            activities=[
                stand_in_verify_miner,
                stand_in_send_miner_command,
                stand_in_record_miner_action,
            ],
        ):
            result = await env.client.execute_workflow(
                workflows.MinerCommandWorkflow.run,
                {"ip": "192.0.2.10", "action": "restart"},
                id="miner-command-check",
                task_queue=workflows.TASK_QUEUE,
            )

    attempts = ATTEMPTS["send_miner_command"]
    print("completion_status: completed")
    print("send_miner_command_attempts: %d" % attempts)
    assert result.get("ok") is True, result
    assert result.get("ip") == "192.0.2.10", result
    assert result.get("action") == "restart", result
    assert attempts == 2, attempts
    print("check passed: one retried failure")


if __name__ == "__main__":
    asyncio.run(main())