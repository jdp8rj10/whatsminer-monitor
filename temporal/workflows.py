"""Durable workflow for miner power commands from the panel."""
from datetime import timedelta

from temporalio import workflow
from temporalio.common import RetryPolicy

with workflow.unsafe.imports_passed_through():
    import activities

TASK_QUEUE = "miner-command"
ACTION_COMMANDS = {
    "restart": "restart_btminer",
    "reboot": "reboot",
    "power_off": "power_off",
    "power_on": "power_on",
}


@workflow.defn
class MinerCommandWorkflow:
    @workflow.run
    async def run(self, request: dict) -> dict:
        ip = str(request.get("ip") or "")
        action = str(request.get("action") or "restart")
        command = ACTION_COMMANDS.get(action)
        if not command:
            raise ValueError("unknown action: %s" % action)

        checked = await workflow.execute_activity(
            activities.verify_miner,
            ip,
            start_to_close_timeout=timedelta(seconds=10),
            retry_policy=RetryPolicy(maximum_attempts=5),
        )

        sent = await workflow.execute_activity(
            activities.send_miner_command,
            {"ip": checked["ip"], "command": command},
            start_to_close_timeout=timedelta(seconds=30),
            retry_policy=RetryPolicy(maximum_attempts=5),
        )

        logged = await workflow.execute_activity(
            activities.record_miner_action,
            {"ip": checked["ip"], "action": action, "reply": sent.get("reply") or {}},
            start_to_close_timeout=timedelta(seconds=15),
            retry_policy=RetryPolicy(maximum_attempts=5),
        )

        return {
            "ip": checked["ip"],
            "action": action,
            "ok": bool(logged.get("ok")),
            "message": logged.get("message") or "",
            "result": logged.get("result") or {},
        }
