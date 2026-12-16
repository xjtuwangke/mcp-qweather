#!/usr/bin/env python3
"""Integration tests: drive the real MCP server against the live QWeather API.

These consume API quota and need a valid ``.env``, so they are opt-in:

    uv run pytest -m integration

The legacy scripted runner (``tests/test_api.py``) is kept for a human-readable
PASS/FAIL table.
"""

from __future__ import annotations

import os
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

import pytest
from fastmcp import Client
from fastmcp.client.transports import PythonStdioTransport

from tests.helpers import result_data

pytestmark = pytest.mark.integration

BEIJING_ID = "101010100"
COORDS = "116.41,39.92"
FUTURE_DATE = (datetime.now() + timedelta(days=10)).strftime("%Y%m%d")

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


@pytest.fixture
async def client():
    transport = PythonStdioTransport(
        os.path.join(ROOT, "server.py"), args=["--stdio"], cwd=ROOT
    )
    async with Client(transport) as mcp_client:
        yield mcp_client


async def call(client, name, **arguments):
    return result_data(await client.call_tool(name, arguments))


# --- registry ----------------------------------------------------------------


async def test_all_expected_tools_are_registered(client):
    names = {tool.name for tool in await client.list_tools()}
    assert names == {
        "city_lookup",
        "poi_lookup",
        "poi_range",
        "top_city",
        "weather_now",
        "weather_daily",
        "weather_hourly",
        "weather_history",
        "alerts_now",
        "minutely_precipitation",
        "indices_forecast",
        "air_now",
        "air_hourly",
        "air_daily",
        "air_station",
        "astronomy_sun",
        "astronomy_moon",
        "solar_elevation_angle",
    }


def _field(tool, name: str):
    """Read a wire field by whichever name this FastMCP/MCP-SDK version uses.

    MCP SDK v2 renamed ``inputSchema``/``outputSchema`` to
    ``input_schema``/``output_schema``; the old names emit a deprecation
    warning, so prefer the new one and fall back for FastMCP 3.x.
    """
    return getattr(tool, name, None) or getattr(
        tool, {"input_schema": "inputSchema", "output_schema": "outputSchema"}[name]
    )


async def test_tools_declare_enums_and_output_schemas(client):
    for tool in await client.list_tools():
        assert _field(tool, "output_schema") is not None, f"{tool.name} has no output schema"
    by_name = {tool.name: tool for tool in await client.list_tools()}
    days = _field(by_name["weather_daily"], "input_schema")["properties"]["days"]
    assert days["enum"] == ["3d", "7d", "10d", "15d", "30d"]
    hours = _field(by_name["weather_hourly"], "input_schema")["properties"]["hours"]
    assert hours["enum"] == ["24h", "72h", "168h"]


# --- geo ---------------------------------------------------------------------


@pytest.mark.parametrize(
    "location",
    [
        BEIJING_ID,
        COORDS,
        "Beijing",
        "西安",
        "São Paulo",
    ],
)
async def test_city_lookup(client, location):
    """City search must accept IDs, coordinates, and free-text names (incl. CJK)."""
    data = await call(client, "city_lookup", location=location, number=3)
    assert data["code"] == "200"
    assert data["location"]


@pytest.mark.parametrize("location", [BEIJING_ID, COORDS])
async def test_city_lookup_with_filters(client, location):
    data = await call(client, "city_lookup", location=location, adm="Beijing", number=3)
    assert data["code"] == "200"


async def test_city_lookup_by_country(client):
    data = await call(client, "city_lookup", location="Tokyo", range="jp", number=3)
    assert data["code"] == "200"


@pytest.mark.parametrize("lang", ["zh", "en"])
async def test_city_lookup_languages(client, lang):
    data = await call(client, "city_lookup", location="Beijing", number=2, lang=lang)
    assert data["code"] == "200"


async def test_poi_lookup_scenic(client):
    data = await call(client, "poi_lookup", location="Beijing", type="scenic", number=3)
    assert data["code"] == "200"
    assert data["poi"]


async def test_poi_lookup_tide_station(client):
    # Tide stations are regional; Qingdao has them. Beijing does not, and the API
    # answers 400 "No Such Location" there even for an otherwise valid request.
    data = await call(client, "poi_lookup", location="Qingdao", type="TSTA", number=3)
    assert data["code"] == "200"


async def test_poi_lookup_rejects_undocumented_type(client):
    with pytest.raises(Exception, match="Invalid Parameter|No Such Location"):
        await call(client, "poi_lookup", location="Beijing", type="ARPT", number=3)


async def test_poi_lookup_with_city_filter(client):
    data = await call(client, "poi_lookup", location="Beijing", city="101010100", number=3)
    assert data["code"] == "200"


async def test_poi_range(client):
    data = await call(client, "poi_range", location=COORDS, type="scenic", radius=5, number=3)
    assert data["code"] == "200"


# --- weather (v1) ------------------------------------------------------------


@pytest.mark.parametrize("location", [BEIJING_ID, COORDS])
async def test_weather_now(client, location):
    data = await call(client, "weather_now", location=location)
    assert data["location"]
    now = data["now"]
    assert now["temperature"] is not None
    assert now["temperatureUnit"] == "°C"
    assert now["conditionText"]


@pytest.mark.parametrize("lang", ["zh", "en"])
async def test_weather_now_languages(client, lang):
    data = await call(client, "weather_now", location=BEIJING_ID, lang=lang)
    assert data["now"]["conditionText"]


@pytest.mark.parametrize("unit", ["m", "i"])
async def test_weather_now_units(client, unit):
    data = await call(client, "weather_now", location=BEIJING_ID, unit=unit)
    assert data["now"]["temperatureUnit"] == ("°F" if unit == "i" else "°C")


@pytest.mark.parametrize("days", ["3d", "7d", "10d"])
async def test_weather_daily(client, days):
    data = await call(client, "weather_daily", location=BEIJING_ID, days=days)
    assert data["daily"], f"no daily entries for {days}"
    assert data["daily"][0]["date"]


@pytest.mark.parametrize("days", ["15d", "30d"])
async def test_weather_daily_beyond_ten_days(client, days):
    # The v1 daily endpoint answers up to 30 days; the client used to clamp at 10.
    data = await call(client, "weather_daily", location=BEIJING_ID, days=days)
    assert len(data["daily"]) == int(days.rstrip("d"))


async def test_weather_daily_dates_are_local_calendar_days(client):
    # Beijing is UTC+8: the UTC instant of a local midnight is the previous date.
    # The default must be the local calendar day.
    data = await call(client, "weather_daily", location=BEIJING_ID, days="3d")
    local_today = datetime.now(ZoneInfo("Asia/Shanghai")).strftime("%Y-%m-%d")
    first = data["daily"][0]
    assert first["date"] == local_today
    assert first["forecastStartTime"].endswith("+08:00")


@pytest.mark.parametrize("hours", ["24h", "72h"])
async def test_weather_hourly(client, hours):
    data = await call(client, "weather_hourly", location=BEIJING_ID, hours=hours)
    assert len(data["hourly"]) == int(hours.rstrip("h"))


async def test_weather_coordinates_are_rounded(client):
    data = await call(client, "weather_now", location="116.41556,39.92687")
    # The rounded value is what is sent upstream and echoed back.
    assert data["location"] == "116.42,39.93"


async def test_weather_history(client):
    yesterday = (datetime.now() - timedelta(days=1)).strftime("%Y%m%d")
    data = await call(client, "weather_history", location_id=BEIJING_ID, date=yesterday)
    assert data["code"] == "200"
    assert data["weatherDaily"]["date"]
    assert data["weatherHourly"]


async def test_top_city(client):
    data = await call(client, "top_city", range="cn", number=3)
    assert data["code"] == "200"
    assert len(data["topCityList"]) == 3


# --- alerts (new) ------------------------------------------------------------


async def test_alerts_now_returns_a_well_formed_answer(client):
    data = await call(client, "alerts_now", lat=39.92, lon=116.41)
    assert data["location"] == "116.41,39.92"
    assert isinstance(data["alerts"], list)
    assert data["count"] == len(data["alerts"])
    # An empty list is a valid answer: it means no alert is in effect.
    for alert in data["alerts"]:
        assert alert["severity"] in {
            "extreme",
            "severe",
            "moderate",
            "minor",
            "unknown",
        }
        assert "criteria" in alert
        assert "responseTypes" in alert
    assert isinstance(data["attributions"], list)


# --- minutely / indices / air ------------------------------------------------


@pytest.mark.parametrize("lang", [None, "zh", "en"])
async def test_minutely_precipitation(client, lang):
    data = await call(
        client, "minutely_precipitation", location=COORDS, **({"lang": lang} if lang else {})
    )
    assert data["code"] == "200"


@pytest.mark.parametrize("lang", ["zh", "en"])
async def test_indices_forecast(client, lang):
    data = await call(
        client, "indices_forecast", location=BEIJING_ID, type="3", days="1d", lang=lang
    )
    assert data["code"] == "200"


async def test_indices_forecast_multiple_types(client):
    data = await call(client, "indices_forecast", location=BEIJING_ID, type="1,2,3", days="3d")
    assert data["code"] == "200"


@pytest.mark.parametrize("lang", [None, "zh", "en"])
async def test_air_now(client, lang):
    data = await call(client, "air_now", lat=39.92, lon=116.41, **({"lang": lang} if lang else {}))
    assert data["indexes"]


@pytest.mark.parametrize("local_time", [None, False, True])
async def test_air_hourly(client, local_time):
    args = {"lat": 39.92, "lon": 116.41}
    if local_time is not None:
        args["local_time"] = local_time
    data = await call(client, "air_hourly", **args)
    assert data["hours"]


async def test_air_daily(client):
    data = await call(client, "air_daily", lat=39.92, lon=116.41, local_time=True)
    assert data["days"]


async def test_air_station(client):
    data = await call(client, "air_station", location_id="P53763")
    assert data["pollutants"]


# --- astronomy ---------------------------------------------------------------


@pytest.mark.parametrize("location", [BEIJING_ID, COORDS])
async def test_astronomy_sun(client, location):
    data = await call(client, "astronomy_sun", location=location, date=FUTURE_DATE)
    assert data["code"] == "200"


@pytest.mark.parametrize("lang", [None, "zh", "en"])
async def test_astronomy_moon(client, lang):
    data = await call(
        client,
        "astronomy_moon",
        location=BEIJING_ID,
        date=FUTURE_DATE,
        **({"lang": lang} if lang else {}),
    )
    assert data["code"] == "200"


async def test_solar_elevation_angle(client):
    data = await call(
        client,
        "solar_elevation_angle",
        location=COORDS,
        date=FUTURE_DATE,
        time="1200",
        tz="0800",
        alt=43,
    )
    assert data["code"] == "200"


# --- boundary coordinates ----------------------------------------------------


@pytest.mark.parametrize(
    ("lat", "lon"),
    [(-90.0, 0.0), (90.0, 0.0), (0.0, -180.0), (0.0, 180.0)],
)
async def test_air_now_accepts_boundary_coordinates(client, lat, lon):
    data = await call(client, "air_now", lat=lat, lon=lon)
    assert isinstance(data, dict) and data
