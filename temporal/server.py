"""Local Temporal dev server with Web UI. Development only, history in memory."""
import asyncio
import os
import signal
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

from temporalio.testing import WorkflowEnvironment


async def main():
    env = await WorkflowEnvironment.start_local(
        dev_server_download_version="v1.10.1",
        dev_server_startup_timeout=timedelta(minutes=1),
        port=7233,
        ui=True,
        ui_port=8233,
    )
    print("Temporal Web UI: http://localhost:8233")
    print("Temporal frontend: localhost:7233 (development only, history in memory)")
    stop = asyncio.Event()
    loop = asyncio.get_running_loop()
    for sig in (signal.SIGINT, signal.SIGTERM):
        try:
            loop.add_signal_handler(sig, stop.set)
        except (NotImplementedError, RuntimeError, ValueError):
            try:
                signal.signal(sig, lambda *_a: loop.call_soon_threadsafe(stop.set))
            except (ValueError, OSError):
                pass
    try:
        await stop.wait()
    except (KeyboardInterrupt, asyncio.CancelledError):
        pass
    finally:
        await env.shutdown()
        print("Temporal dev server stopped")


if __name__ == "__main__":
    asyncio.run(main())