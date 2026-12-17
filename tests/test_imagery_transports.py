"""Bounded smoke tests for the imagery CLI transports; no provider calls."""
import asyncio
import os
import socket
import subprocess
import sys
import time
from pathlib import Path

import pytest

# General CI does not install imagery. The dedicated job rejects every skip.
pytest.importorskip("fastmcp")

from fastmcp import Client
from fastmcp.client.transports import SSETransport, StdioTransport

ROOT = Path(__file__).resolve().parents[1]
HOST = "127.0.0.1"
TOOLS = {"fetch_imagery", "query_imagery_metadata", "compare_imagery"}


async def _assert_tool_inventory(transport):
    async with asyncio.timeout(10):
        async with Client(transport) as client:
            assert {item.name for item in await client.list_tools()} == TOOLS


def _server_env(home):
    return {"HOME": str(home), "PATH": os.defpath, "NO_PROXY": HOST, "no_proxy": HOST}


def test_imagery_stdio_cli(tmp_path):
    asyncio.run(_assert_tool_inventory(StdioTransport(
        command=sys.executable,
        args=["-m", "imagery.server", "--transport", "stdio"],
        cwd=str(ROOT),
        env=_server_env(tmp_path),
        keep_alive=False,
    )))


def test_imagery_loopback_sse_cli(tmp_path, monkeypatch):
    # The only contacted address is the ephemeral loopback listener.
    monkeypatch.setenv("NO_PROXY", HOST)
    monkeypatch.setenv("no_proxy", HOST)
    with socket.socket() as reservation:
        reservation.bind((HOST, 0))
        port = reservation.getsockname()[1]
    with (tmp_path / "imagery-server.log").open("wb") as log:
        proc = subprocess.Popen(
            [sys.executable, "-m", "imagery.server", "--transport", "sse", "--host", HOST, "--port", str(port)],
            cwd=ROOT,
            env=_server_env(tmp_path),
            stdin=subprocess.DEVNULL,
            stdout=log,
            stderr=subprocess.STDOUT,
        )
        try:
            started = time.monotonic() + 10
            while proc.poll() is None and time.monotonic() < started:
                try:
                    with socket.create_connection((HOST, port), timeout=0.2):
                        break
                except OSError:
                    time.sleep(0.1)
            else:
                server_log = (tmp_path / "imagery-server.log").read_text(errors="replace")
                raise AssertionError(f"Imagery SSE did not start on loopback: {server_log[-2000:]}")
            asyncio.run(_assert_tool_inventory(SSETransport(f"http://{HOST}:{port}/sse")))
        finally:
            if proc.poll() is None:
                proc.terminate()
                try:
                    proc.wait(timeout=4)
                except subprocess.TimeoutExpired:
                    proc.kill()
                    proc.wait(timeout=4)
