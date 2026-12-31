"""Start one miner command workflow. This runs real commands on the real miner."""
import asyncio
import os
import subprocess
import sys
import uuid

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

import workflows


async def main():
    ip = sys.argv[1] if len(sys.argv) > 1 else "192.168.1.10"
    action = sys.argv[2] if len(sys.argv) > 2 else "restart"
    config = ClientConfig.load_client_connect_config()
    config.setdefault("target_host", "localhost:7233")
    client = await Client.connect(**config)
    handle = await client.start_workflow(
        workflows.MinerCommandWorkflow.run,
        {"ip": ip, "action": action},
        id="miner-command-%s-%s" % (ip.replace(".", "-"), uuid.uuid4().hex[:8]),
        task_queue=workflows.TASK_QUEUE,
    )
    print("Started workflow %s for %s (%s)" % (handle.id, ip, action))
    result = await handle.result()
    print("Workflow result: %s" % result)


if __name__ == "__main__":
    asyncio.run(main())