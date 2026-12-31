"""Run a Temporal worker for the miner command workflow."""
import asyncio
import os
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor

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

from temporalio.client import Client
from temporalio.envconfig import ClientConfig
from temporalio.worker import Worker

import activities
import workflows


async def main():
    config = ClientConfig.load_client_connect_config()
    config.setdefault("target_host", "localhost:7233")
    client = await Client.connect(**config)
    with ThreadPoolExecutor(max_workers=8) as executor:
        worker = Worker(
            client,
            task_queue=workflows.TASK_QUEUE,
            workflows=[workflows.MinerCommandWorkflow],
            activities=[
                activities.verify_miner,
                activities.send_miner_command,
                activities.record_miner_action,
            ],
            activity_executor=executor,
        )
        print("Worker started on task queue: %s" % workflows.TASK_QUEUE)
        await worker.run()


if __name__ == "__main__":
    asyncio.run(main())
