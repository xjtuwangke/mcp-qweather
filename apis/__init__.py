"""Shared HTTP client with connection pooling.

A single ``httpx.AsyncClient`` is reused for every request so connections are
pooled instead of re-established per call. It is closed by the server lifespan
(see ``server.py``), which avoids leaking sockets on shutdown.
"""

from __future__ import annotations

import httpx

_shared_http_client: httpx.AsyncClient | None = None

DEFAULT_TIMEOUT = 10.0


def get_shared_http_client() -> httpx.AsyncClient:
    global _shared_http_client
    if _shared_http_client is None or _shared_http_client.is_closed:
        _shared_http_client = httpx.AsyncClient(
            headers={"Accept-Encoding": "gzip"},
            timeout=DEFAULT_TIMEOUT,
        )
    return _shared_http_client


async def close_shared_http_client() -> None:
    global _shared_http_client
    if _shared_http_client is not None and not _shared_http_client.is_closed:
        await _shared_http_client.aclose()
    _shared_http_client = None


from .alerts import AlertAPI  # noqa: E402
from .geo import GeoAPI  # noqa: E402
from .history import HistoryAPI  # noqa: E402
from .minutely import MinutelyAPI  # noqa: E402
from .weather import WeatherAPI  # noqa: E402

__all__ = [
    "AlertAPI",
    "GeoAPI",
    "HistoryAPI",
    "MinutelyAPI",
    "WeatherAPI",
    "close_shared_http_client",
    "get_shared_http_client",
]
