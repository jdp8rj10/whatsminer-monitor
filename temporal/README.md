# Temporal workflow plan: miner power command from the panel

What Temporal does: When a step fails, Temporal retries it. When the process crashes, the workflow resumes from the last saved step instead of starting over. Temporal calls this durable execution, and it is open source (MIT).

## Process

Restart, reboot, power off or power on a miner from the panel.

File: `server/app.py` (routes `/api/miner/<ip>/restart`, `/reboot`, `/power_off`, `/power_on`
call `write_cmd()` and `log_action()`).

The app code is unchanged. The Temporal workflow calls the existing functions through
lazy wrappers, so the Flask app keeps working exactly as before until someone wires it in.

## Activities (in order)

1. `verify_miner` -> `app.normalize_ip`, `app.valid_ipv4`, `app.known_miner`
   Checks that the IP is a known miner. Retryable failure: miner state is not loaded yet
   or a data file read fails for a moment. An unknown miner is a normal rejection.
2. `send_miner_command` -> `app.write_cmd` (`app.get_token`, `app.calc_token`, `app.send_cmd`)
   Gets a token from the miner, sends the command on TCP port 4028, strips token fields.
   Retryable failures: miner timeout, no route, host unreachable, port refused, socket error,
   token already used (Code 136). A retry fetches a new token.
3. `record_miner_action` -> `app.log_action` (`app.write_failed`, `app.write_error_text`, `app.add_event`)
   Writes the event to the miner event log and sends the optional Svix webhook.
   Retryable failures: event log write error, Svix HTTP error. The Svix `event_id` is the
   idempotency key, so a retried webhook is de-duplicated.

The miner admin password (`MINER_PASSWORD`) is read inside the activity. It never enters
workflow inputs, results or history.

## Files

- `temporal/activities.py`: lazy `@activity.defn` wrappers around the existing functions.
- `temporal/workflows.py`: `MinerCommandWorkflow`, one `execute_activity` per step with
  `RetryPolicy(maximum_attempts=5)`.
- `temporal/worker.py`: connects a `Client` and runs a `Worker` with a thread pool executor.
- `temporal/starter.py`: connects a `Client` and starts one workflow.
- `temporal/server.py`: local Temporal dev server on port 7233 with Web UI on port 8233.
- `temporal/check.py`: isolated retry test with stand-in activities only.

## Commands

Use the project `.venv` (Python 3.11+) and install the app dependencies first
(`pip install -r requirements.txt` and `pip install temporalio==1.37.0` in the venv).

Development server (terminal 1, stays running, history in memory only):

    python temporal/server.py

Then open the Web UI at http://localhost:8233

Worker (terminal 2, needs the app dependencies):

    python temporal/worker.py

Starter (terminal 3, needs the app dependencies):

    python temporal/starter.py <miner-ip> <restart|reboot|power_off|power_on>

The starter runs real calls: the worker sends a real command to the real miner on port 4028
and writes a real event. Use it only on a miner you want to control.
Repeat starts are safe for the log and the webhook because the Svix `event_id` is the
idempotency key; a miner command itself is not de-duplicated, so a retry sends the command
again with a fresh token.

Isolated retry test (no real miner, no app dependencies, no account):

    python temporal/check.py

The test starts a local Temporal dev server, runs the real workflow with stand-in activities
under the real activity names, makes one stand-in fail once, and checks that the workflow
completes after exactly two attempts.

## Environment

- `MINER_PASSWORD`: miner admin password, read by the activity from the app environment.
- Optional Temporal client settings from `ClientConfig.load_client_connect_config()`.

## Learn more

- Temporal Python tutorials: https://learn.temporal.io/getting_started/python/
