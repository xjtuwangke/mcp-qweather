#!/usr/bin/env python3
"""Health endpoint test.

The health route only exists in HTTP mode, so this starts the server itself on a
free port instead of assuming one is already running.

Run: uv run pytest -m integration tests/test_health.py
"""

from __future__ import annotations

import os
import socket
import subprocess
import sys
import time

import httpx
import pytest

pytestmark = pytest.mark.integration

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def _free_port() -> int:
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return sock.getsockname()[1]


@pytest.fixture(scope="module")
def server():
    port = _free_port()
    env = {
        **os.environ,
        "MCP_HOST": "127.0.0.1",
        "MCP_PORT": str(port),
    }
    process = subprocess.Popen(
        [sys.executable, os.path.join(ROOT, "server.py")],
        cwd=ROOT,
        env=env,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    base_url = f"http://127.0.0.1:{port}"
    try:
        deadline = time.time() + 30
        while time.time() < deadline:
            try:
                if httpx.get(f"{base_url}/.well-known/health", timeout=1.0).status_code == 200:
                    break
            except httpx.HTTPError:
                time.sleep(0.3)
        yield base_url
    finally:
        process.terminate()
        process.wait(timeout=10)


def test_health_endpoint(server):
    response = httpx.get(f"{server}/.well-known/health", timeout=10.0)
    assert response.status_code == 200
    assert response.json() == {"status": "ok"}


def test_mcp_endpoint_serves_tools(server):
    from fastmcp import Client

    async def list_tools():
        async with Client(f"{server}/mcp") as client:
            return await client.list_tools()

    import asyncio

    tools = asyncio.run(list_tools())
    assert len(tools) == 18
