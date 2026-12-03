"""The combined service must stop both processes when one exits."""

import importlib.util
import signal
from pathlib import Path
from unittest.mock import patch


_SPEC = importlib.util.spec_from_file_location(
    "service_processes", Path(__file__).resolve().parents[2] / "service_processes.py"
)
assert _SPEC is not None and _SPEC.loader is not None
service_processes = importlib.util.module_from_spec(_SPEC)
_SPEC.loader.exec_module(service_processes)


class FakeProcess:
    def __init__(self, status=None):
        self.status = status
        self.terminated = False

    def poll(self):
        return self.status

    def terminate(self):
        self.terminated = True
        self.status = -15

    def wait(self, timeout=None):
        return self.status


def test_worker_exit_stops_api() -> None:
    worker, api = FakeProcess(status=2), FakeProcess()
    with patch.object(service_processes.subprocess, "Popen", side_effect=[worker, api]):
        assert service_processes.main() == 1
    assert api.terminated


def test_api_exit_stops_worker() -> None:
    worker, api = FakeProcess(), FakeProcess(status=3)
    with patch.object(service_processes.subprocess, "Popen", side_effect=[worker, api]):
        assert service_processes.main() == 1
    assert worker.terminated


def test_shutdown_signal_stops_both() -> None:
    worker, api = FakeProcess(), FakeProcess()
    handlers = {}

    def register(signum, handler):
        handlers[signum] = handler

    def send_shutdown(_seconds):
        handlers[signal.SIGTERM](signal.SIGTERM, None)

    with patch.object(service_processes.subprocess, "Popen", side_effect=[worker, api]), \
         patch.object(service_processes.signal, "signal", side_effect=register), \
         patch.object(service_processes.time, "sleep", side_effect=send_shutdown):
        assert service_processes.main() == 0
    assert worker.terminated and api.terminated
