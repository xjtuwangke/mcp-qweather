#!/usr/bin/env python3
"""Protocol-level validation tests.

These check that bad input surfaces as a clear ``ToolError`` over the MCP wire
(not just as a Python exception inside a validator), which is what an agent
actually sees.
"""

from __future__ import annotations

import os

import pytest
from fastmcp import Client
from fastmcp.client.transports import PythonStdioTransport

pytestmark = pytest.mark.integration

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
BEIJING_ID = "101010100"
COORDS = "116.41,39.92"


@pytest.fixture
async def client():
    transport = PythonStdioTransport(
        os.path.join(ROOT, "server.py"), args=["--stdio"], cwd=ROOT
    )
    async with Client(transport) as mcp_client:
        yield mcp_client


async def expect_error(client, tool, arguments, *fragments):
    with pytest.raises(Exception) as excinfo:
        await client.call_tool(tool, arguments)
    message = str(excinfo.value)
    for fragment in fragments:
        assert fragment.lower() in message.lower(), f"{fragment!r} not in {message!r}"
    return message


async def test_invalid_coordinates(client):
    await expect_error(client, "poi_range", {"location": "invalid,coords"}, "Invalid coordinates")


async def test_invalid_radius(client):
    await expect_error(client, "poi_range", {"location": COORDS, "radius": 100}, "Radius")


async def test_invalid_date_format(client):
    await expect_error(client, "astronomy_sun", {"location": BEIJING_ID, "date": "2026-02-01"}, "Invalid date")


async def test_invalid_date_calendar(client):
    await expect_error(client, "astronomy_sun", {"location": BEIJING_ID, "date": "20261301"}, "Invalid date")


async def test_invalid_days(client):
    await expect_error(client, "weather_daily", {"location": BEIJING_ID, "days": "5d"}, "days")


async def test_invalid_hours(client):
    await expect_error(client, "weather_hourly", {"location": BEIJING_ID, "hours": "48h"}, "hours")


async def test_invalid_unit(client):
    # `unit` is a Literal, so the schema rejects a bad value before the tool body
    # runs. The error names the field and the accepted values.
    await expect_error(client, "weather_now", {"location": BEIJING_ID, "unit": "x"}, "unit", "'m' or 'i'")


async def test_invalid_language_is_reported(client):
    await expect_error(client, "weather_now", {"location": BEIJING_ID, "lang": "ja"}, "lang", "'zh' or 'en'")


async def test_invalid_latitude(client):
    await expect_error(client, "air_now", {"lat": 100, "lon": 116.41}, "Latitude")


async def test_invalid_longitude(client):
    await expect_error(client, "air_now", {"lat": 39.92, "lon": 200}, "Longitude")


async def test_invalid_country_code(client):
    await expect_error(client, "city_lookup", {"location": "Tokyo", "range": "xxx"}, "country code")


async def test_invalid_timezone_range(client):
    await expect_error(
        client,
        "solar_elevation_angle",
        {"location": COORDS, "date": "20261214", "time": "1200", "tz": "9900", "alt": 43.5},
        "Invalid timezone",
    )


async def test_invalid_altitude(client):
    await expect_error(
        client,
        "solar_elevation_angle",
        {"location": COORDS, "date": "20261214", "time": "1200", "tz": "0800", "alt": 20000},
        "Altitude",
    )


async def test_invalid_number(client):
    await expect_error(client, "city_lookup", {"location": "Beijing", "number": 100}, "between 1 and 20")


async def test_invalid_indices_type(client):
    await expect_error(
        client, "indices_forecast", {"location": BEIJING_ID, "type": "99"}, "Invalid index type"
    )


async def test_unknown_tool_is_reported(client):
    await expect_error(client, "does_not_exist", {}, "Unknown tool")
