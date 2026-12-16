"""MCP server middlewares."""

from __future__ import annotations

import logging

from fastmcp.server.middleware.caching import ResponseCachingMiddleware

logger = logging.getLogger(__name__)

_UNSET = object()


class ResilientCacheMiddleware(ResponseCachingMiddleware):
    """Response caching that never lets a cache-backend error fail a tool call.

    The upstream middleware lets any cache-backend error (a failed ``get`` /
    ``put``, an unserialisable result) propagate to the caller, which turns a
    caching problem into a spurious tool failure.

    The fallback must not re-run the tool. A tool error is not a cache error:
    re-invoking the handler would spend QWeather quota twice for a request that
    already failed, and QWeather explicitly asks clients not to retry errors
    blindly. So we record whether the real handler ran and, if it raised,
    re-raise the original exception unchanged. Only a failure *before* the
    handler ran (a failed cache lookup) falls back to calling it once, uncached.
    """

    async def on_call_tool(self, context, call_next):
        ran = False
        result = _UNSET

        async def once(ctx):
            nonlocal ran, result
            ran = True
            result = await call_next(ctx)
            return result

        try:
            return await super().on_call_tool(context, once)
        except Exception:
            name = context.message.name
            if not ran:
                logger.warning("Response cache lookup failed for %r; bypassing cache", name)
                return await call_next(context)
            if result is _UNSET:
                # The tool itself raised — propagate it, never call it again.
                raise
            logger.warning("Response cache write failed for %r; returning uncached result", name)
            return result
