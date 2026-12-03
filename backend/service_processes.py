"""Run the HTTP API and email outbox worker in one service instance."""

from __future__ import annotations

import os
import signal
import subprocess
import sys
import time


def main() -> int:
    children: list[subprocess.Popen[bytes]] = []
    stopping = False

    def stop(_signum: int, _frame: object) -> None:
        nonlocal stopping
        stopping = True
        for child in children:
            if child.poll() is None:
                child.terminate()

    signal.signal(signal.SIGTERM, stop)
    signal.signal(signal.SIGINT, stop)

    try:
        children.append(
            subprocess.Popen(
                [sys.executable, "-m", "sketch2life.infrastructure.platform_admin.email_worker", "--loop"]
            )
        )
        children.append(
            subprocess.Popen(
                [
                    sys.executable, "-m", "uvicorn", "sketch2life.main:app",
                    "--host", "0.0.0.0", "--port", os.environ.get("PORT", "8000"),
                ]
            )
        )
        while not stopping:
            for child in children:
                status = child.poll()
                if status is not None:
                    print(f"Service child process exited with status {status}", flush=True)
                    return 1
            time.sleep(1)
        return 0
    finally:
        for child in children:
            if child.poll() is None:
                child.terminate()
        for child in children:
            try:
                child.wait(timeout=10)
            except subprocess.TimeoutExpired:
                child.kill()
                child.wait()


if __name__ == "__main__":
    raise SystemExit(main())
