"""Bounded pipeline tracking tests; no actual producer pipeline or data."""
import asyncio
import io
import subprocess
import sys
import time
from unittest.mock import Mock

from fastapi import FastAPI, Request
from fastapi.testclient import TestClient

from server.backend import main
from server.backend.operator_access import TOKEN_ENV
from server.backend.pipeline_job import MAX_LOG_CHUNKS, PipelineJob


def wait_for_snapshot(job):
    deadline = time.monotonic() + 8
    while time.monotonic() < deadline:
        snapshot = job.snapshot(0)
        if snapshot[2]:
            return snapshot
        time.sleep(0.02)
    raise AssertionError("fixture worker output was not drained")


def test_disconnected_pipe_is_drained_and_tail_replays_to_two_readers(tmp_path):
    # Real synthetic child writes well beyond an OS pipe buffer. No subscriber
    # connects until exit; no actual run_all.py, data, or network is involved.
    child = subprocess.Popen(
        [sys.executable, "-c", "for i in range(2000): print(f'fixture {i:04} '+ 'x'*200)"],
        stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, cwd=tmp_path,
    )
    job = PipelineJob(child)
    try:
        snapshot = wait_for_snapshot(job)
        assert snapshot == job.snapshot(0)
        cursor, lines, finished, rc = snapshot
        assert cursor == 2000 and finished and rc == 0
        assert len(lines) == MAX_LOG_CHUNKS + 1
        assert lines[0].startswith("[Earlier pipeline output omitted")
        assert lines[-1].startswith("fixture 1999")
        assert job.snapshot(cursor)[1] == []
    finally:
        if child.poll() is None:
            child.kill()
            child.wait()


def test_revocation_during_log_replay_stops_before_next_chunk(monkeypatch):
    monkeypatch.setenv(TOKEN_ENV, "x" * 40)
    monkeypatch.setenv("PRII_ACCESS_MODE", "operator")
    proc = Mock()
    proc.stdout = io.StringIO("first fixture\nsecond fixture\n")
    proc.wait.return_value = 0
    job = PipelineJob(proc)
    wait_for_snapshot(job)
    request = Request({"type": "http", "headers": [(b"authorization", b"Bearer " + b"x" * 40)]})

    async def run():
        stream = main._stream_stdout(job, request)
        assert await anext(stream) == {"data": "first fixture"}
        monkeypatch.setenv(TOKEN_ENV, "y" * 40)
        assert [item async for item in stream] == []
    asyncio.run(run())


def test_stop_timeout_retains_identity_and_refuses_second_writer(monkeypatch):
    monkeypatch.setenv(TOKEN_ENV, "x" * 40)
    monkeypatch.setenv("PRII_ACCESS_MODE", "operator")
    proc = Mock()
    proc.stdout = io.StringIO("")
    proc.poll.return_value = None
    def wait(timeout=None):
        if timeout is not None:
            raise subprocess.TimeoutExpired("fixture", timeout)
        return 0
    proc.wait.side_effect = wait
    job = PipelineJob(proc)
    monkeypatch.setattr(main, "_jobs", {"fixture": job})
    app = FastAPI()
    app.include_router(main.app.router)
    client = TestClient(app)
    auth = {"Authorization": "Bearer " + "x" * 40}
    assert client.delete("/pipeline/fixture", headers=auth).status_code == 409
    assert main._jobs["fixture"] is job
    assert client.get("/pipeline/status/fixture", headers=auth).json()["status"] == "running"
    assert client.post("/pipeline/run", headers=auth).status_code == 409
    proc.terminate.assert_called_once()
