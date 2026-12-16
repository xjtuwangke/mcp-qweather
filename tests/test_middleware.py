#!/usr/bin/env python3
"""Offline tests for the response-cache middleware behaviour.

No network: tools are in-process fakes that count how often they run.
"""

from __future__ import annotations

import pytest
from fastmcp import Client, FastMCP
from fastmcp.server.middleware.caching import CallToolSettings

from middleware import ResilientCacheMiddleware


def _build(tool_body, ttl: int = 60):
    """Create a one-tool FastMCP server plus a call counter."""
    mcp = FastMCP("cache-test")
    calls = {"n": 0}

    @mcp.tool()
    async def ping() -> dict:
        calls["n"] += 1
        return await tool_body(calls["n"])

    mcp.add_middleware(
        ResilientCacheMiddleware(
            call_tool_settings=CallToolSettings(ttl=ttl, enabled=ttl > 0)
        )
    )
    return mcp, calls


async def test_successful_result_is_cached():
    async def body(n):
        return {"n": n}

    mcp, calls = _build(body)
    async with Client(mcp) as client:
        first = await client.call_tool("ping", {})
        second = await client.call_tool("ping", {})
    assert calls["n"] == 1, "second identical call should come from the cache"
    assert first.structured_content == second.structured_content == {"n": 1}


async def test_tool_error_is_not_retried_by_the_middleware():
    # Regression: the middleware used to wrap the whole call in try/except and
    # re-run the tool on any exception, spending API quota twice per failure.
    async def body(n):
        raise ValueError("upstream said no")

    mcp, calls = _build(body)
    async with Client(mcp) as client:
        with pytest.raises(Exception, match="upstream said no"):
            await client.call_tool("ping", {})
    assert calls["n"] == 1, "a failing tool must run exactly once"


async def test_ttl_zero_disables_caching():
    # Regression: ttl=0 stored entries that expired immediately and still
    # answered the next call from the cache.
    async def body(n):
        return {"n": n}

    mcp, calls = _build(body, ttl=0)
    async with Client(mcp) as client:
        await client.call_tool("ping", {})
        await client.call_tool("ping", {})
    assert calls["n"] == 2


async def test_failed_cache_lookup_still_runs_the_tool_once():
    async def body(n):
        return {"n": n}

    mcp, calls = _build(body)

    async with Client(mcp) as client:
        # Break the backend mid-flight: the first call populates, then the
        # cache's get() raises. The tool must still answer, exactly once.
        await client.call_tool("ping", {})

        middleware = next(
            m for m in mcp.middleware if isinstance(m, ResilientCacheMiddleware)
        )

        async def boom(*args, **kwargs):
            raise RuntimeError("cache backend down")

        middleware._call_tool_cache.get = boom  # type: ignore[method-assign]
        result = await client.call_tool("ping", {})
    # The first call ran once; the second call falls back to a single uncached
    # execution — it must not be executed twice because the cache failed.
    assert result.structured_content["n"] == 2
    assert calls["n"] == 2
