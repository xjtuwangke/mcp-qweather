"""MCP server exposing the QWeather API as tools.

Design notes for agent callers:
  * Every tool is read-only and talks to a third-party service, so it is
    annotated with ``readOnlyHint``/``openWorldHint``.
  * Parameters that only accept a fixed set of values are typed as ``Literal``
    so the JSON Schema carries an ``enum`` and a model can pick a valid value
    without a failed call.
  * Every tool declares an ``output_schema`` so callers know the shape of the
    result up front.
  * Failures raise ``ToolError`` with an actionable message (see
    ``QWeatherAPIError.hint``).
"""

from __future__ import annotations

import logging
import os
import sys
from contextlib import asynccontextmanager
from typing import Literal

os.environ.setdefault("TZ", os.environ.get("TZ", "Asia/Shanghai"))

LOG_FORMAT = "%(asctime)s - %(name)s - %(levelname)s - %(message)s"
LOG_DATEFMT = "%Y-%m-%d %H:%M:%S"

logging.basicConfig(level=logging.INFO, format=LOG_FORMAT, datefmt=LOG_DATEFMT)

# FastMCP renders uvicorn's access log with its own timestamp format.
uvicorn_logger = logging.getLogger("uvicorn.access")
uvicorn_logger.handlers.clear()
uvicorn_handler = logging.StreamHandler(sys.stdout)
uvicorn_handler.setFormatter(logging.Formatter(fmt="%(asctime)s - %(message)s", datefmt=LOG_DATEFMT))
uvicorn_logger.addHandler(uvicorn_handler)
uvicorn_logger.setLevel(logging.INFO)

from fastmcp import FastMCP  # noqa: E402
from fastmcp.server.middleware.caching import CallToolSettings  # noqa: E402

from apis import (  # noqa: E402
    AlertAPI,
    GeoAPI,
    HistoryAPI,
    MinutelyAPI,
    WeatherAPI,
    close_shared_http_client,
)
from apis.base import (  # noqa: E402
    validate_altitude,
    validate_date,
    validate_lang,
    validate_latitude,
    validate_location_id,
    validate_longitude,
    validate_number,
    validate_radius,
    validate_time,
    validate_timezone,
    validate_unit,
)
from config import settings  # noqa: E402
from middleware import ResilientCacheMiddleware  # noqa: E402

logger = logging.getLogger(__name__)

Lang = Literal["zh", "en"]
Unit = Literal["m", "i"]
Days = Literal["3d", "7d", "10d", "15d", "30d"]
Hours = Literal["24h", "72h", "168h"]
IndicesDays = Literal["1d", "3d"]
Location = str

LOCATION_DESC = (
    "LocationID (e.g. '101010100', from city_lookup) or 'lon,lat' coordinates "
    "(e.g. '116.41,39.92'). Coordinates are rounded to 2 decimals."
)
COORDS_DESC = "Coordinates as 'lon,lat' (e.g. '116.41,39.92'). Rounded to 2 decimals."
LANG_DESC = "'zh' for Chinese, 'en' for English. Omit for the API default."
UNIT_DESC = "'m' for metric (default) or 'i' for imperial."


# ---------------------------------------------------------------------------
# Output schemas
# ---------------------------------------------------------------------------

OBJECT = {"type": "object", "additionalProperties": True}

OUTPUT_CITY = {
    "type": "object",
    "properties": {
        "code": {"type": "string"},
        "location": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "name": {"type": "string"},
                    "id": {"type": "string"},
                    "lat": {"type": "string"},
                    "lon": {"type": "string"},
                    "adm1": {"type": "string"},
                    "adm2": {"type": "string"},
                    "country": {"type": "string"},
                },
            },
        },
    },
    "required": ["code"],
}

OUTPUT_POI = {
    "type": "object",
    "properties": {
        "code": {"type": "string"},
        "poi": {"type": "array", "items": OBJECT},
    },
    "required": ["code"],
}

OUTPUT_TOP_CITY = {
    "type": "object",
    "properties": {
        "code": {"type": "string"},
        "topCityList": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "name": {"type": "string"},
                    "id": {"type": "string"},
                    "lat": {"type": "string"},
                    "lon": {"type": "string"},
                    "adm1": {"type": "string"},
                    "adm2": {"type": "string"},
                    "country": {"type": "string"},
                    "tz": {"type": "string"},
                },
            },
        },
    },
    "required": ["code"],
}

OUTPUT_WEATHER_HISTORY = {
    "type": "object",
    "properties": {
        "code": {"type": "string"},
        "weatherDaily": {"type": "object"},
        "weatherHourly": {"type": "array", "items": OBJECT},
    },
    "required": ["code"],
}

OUTPUT_WEATHER_NOW = {
    "type": "object",
    "properties": {
        "location": {"type": "string"},
        "attributions": {"type": "array", "items": {"type": "string"}},
        "now": {
            "type": "object",
            "properties": {
                "observedAt": {"type": "string"},
                "temperature": {"type": ["number", "null"]},
                "feelsLike": {"type": ["number", "null"]},
                "temperatureUnit": {"type": "string"},
                "conditionCode": {"type": "string"},
                "conditionText": {"type": "string"},
                "humidity": {"type": ["number", "null"], "description": "Fraction 0-1"},
                "wind": {"type": "object"},
                "windGust": {"type": ["number", "null"]},
                "precipitation": {"type": "object"},
                "pressure": {"type": ["number", "null"]},
                "pressureUnit": {"type": "string"},
                "visibility": {"type": ["number", "null"]},
                "visibilityUnit": {"type": "string"},
                "dewPoint": {"type": ["number", "null"]},
                "cloudCover": {"type": ["number", "null"], "description": "Fraction 0-1"},
                "uvIndex": {"type": ["number", "null"]},
            },
        },
    },
    "required": ["location", "now"],
}

OUTPUT_WEATHER_DAILY = {
    "type": "object",
    "properties": {
        "location": {"type": "string"},
        "attributions": {"type": "array", "items": {"type": "string"}},
        "daily": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "date": {"type": "string"},
                    "tempMax": {"type": ["number", "null"]},
                    "tempMin": {"type": ["number", "null"]},
                    "tempAvg": {"type": ["number", "null"]},
                    "conditionDayCode": {"type": "string"},
                    "conditionDayText": {"type": "string"},
                    "conditionNightCode": {"type": "string"},
                    "conditionNightText": {"type": "string"},
                    "uvIndexMax": {"type": ["number", "null"]},
                    "astro": {"type": "object"},
                },
            },
        },
    },
    "required": ["location", "daily"],
}

OUTPUT_WEATHER_HOURLY = {
    "type": "object",
    "properties": {
        "location": {"type": "string"},
        "attributions": {"type": "array", "items": {"type": "string"}},
        "hourly": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "forecastTime": {"type": "string"},
                    "temperature": {"type": ["number", "null"]},
                    "feelsLike": {"type": ["number", "null"]},
                    "conditionCode": {"type": "string"},
                    "conditionText": {"type": "string"},
                    "humidity": {"type": ["number", "null"]},
                    "wind": {"type": "object"},
                    "precipitation": {"type": "object"},
                },
            },
        },
    },
    "required": ["location", "hourly"],
}

OUTPUT_ALERTS = {
    "type": "object",
    "properties": {
        "location": {"type": "string"},
        "attributions": {"type": "array", "items": {"type": "string"}},
        "zeroResult": {"type": "boolean"},
        "count": {"type": "integer"},
        "alerts": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "id": {"type": "string"},
                    "eventType": {"type": "string"},
                    "severity": {
                        "type": "string",
                        "enum": ["extreme", "severe", "moderate", "minor", "unknown"],
                    },
                    "urgency": {"type": "string"},
                    "certainty": {"type": "string"},
                    "headline": {"type": "string"},
                    "description": {"type": "string"},
                    "criteria": {"type": ["string", "null"]},
                    "responseTypes": {"type": "array", "items": {"type": "string"}},
                    "instruction": {"type": "string"},
                    "expireTime": {"type": "string"},
                },
            },
        },
    },
    "required": ["location", "alerts", "count"],
}

OUTPUT_INDICES = {
    "type": "object",
    "properties": {
        "code": {"type": "string"},
        "daily": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "date": {"type": "string"},
                    "type": {"type": "string"},
                    "name": {"type": "string"},
                    "level": {"type": "string"},
                    "category": {"type": "string"},
                    "text": {"type": "string"},
                },
            },
        },
    },
    "required": ["code"],
}

OUTPUT_MINUTELY = {
    "type": "object",
    "properties": {
        "code": {"type": "string"},
        "summary": {"type": "string"},
        "minutely": {"type": "array", "items": OBJECT},
    },
    "required": ["code"],
}

OUTPUT_AIR = {"type": "object", "properties": {"metadata": OBJECT, "indexes": {"type": "array"}}}

OUTPUT_AIR_FORECAST = {
    "type": "object",
    "properties": {"metadata": OBJECT, "hours": {"type": "array"}, "days": {"type": "array"}},
}

OUTPUT_ASTRONOMY = {"type": "object", "properties": {"code": {"type": "string"}}, "required": ["code"]}

READ_ONLY = {"readOnlyHint": True, "destructiveHint": False, "openWorldHint": True}


# ---------------------------------------------------------------------------
# Lifespan: close the pooled HTTP client on shutdown
# ---------------------------------------------------------------------------


@asynccontextmanager
async def lifespan(_server: FastMCP):
    try:
        yield {}
    finally:
        await close_shared_http_client()
        logger.info("Closed shared HTTP client")


mcp = FastMCP(
    "Weather MCP",
    instructions=(
        "Weather, air quality, astronomy and severe-weather-alert data from QWeather "
        "(和风天气). Resolve a place with city_lookup first, then pass the returned "
        "LocationID (or 'lon,lat' coordinates) to the other tools. "
        "weather_now/alerts_now answer for right now; daily/hourly tools answer for "
        "forecasts. Units are metric by default; pass unit='i' for imperial."
    ),
    lifespan=lifespan,
    mask_error_details=False,
)

# Cache identical tool calls briefly: QWeather bills per request and asks
# clients to cache. Read-only data only, so this is safe.
#
# `ResilientCacheMiddleware` is used instead of the stock class: a cache-backend
# failure must never surface as a tool error. `enabled` is set explicitly
# because a ttl of 0 does not disable caching upstream — it stores entries that
# expire immediately and still answers the second call from the cache.
mcp.add_middleware(
    ResilientCacheMiddleware(
        call_tool_settings=CallToolSettings(
            ttl=max(0, settings.cache_ttl),
            enabled=settings.cache_ttl > 0,
        )
    )
)

geo_api = GeoAPI()
weather_api = WeatherAPI()
minutely_api = MinutelyAPI()
alert_api = AlertAPI()
history_api = HistoryAPI()


# =============================================================================
# Geo tools
# =============================================================================


@mcp.tool(annotations=READ_ONLY, output_schema=OUTPUT_CITY)
async def city_lookup(
    location: str,
    adm: str | None = None,
    range: str | None = None,
    number: int = 10,
    lang: Lang | None = None,
) -> dict:
    """Search for a city and get its LocationID, coordinates and timezone.

    Use this first when you only know a place name: every other tool accepts
    either the returned LocationID or the returned coordinates.

    Args:
        location: City name (e.g. "Beijing"), LocationID (e.g. "101010100"), or
            'lon,lat' coordinates (e.g. "116.41,39.92"). A name may be returned
            in several matches — pick the most specific adm2/adm1.
        adm: Filter by administrative district: adm1 is the province/state
            (e.g. "Beijing", "Guangdong"), adm2 the city. QWeather's levels may
            not match official divisions.
        range: ISO 3166 alpha-2 country code to restrict results (e.g. "cn").
        number: Maximum number of matches, 1-20.
        lang: 'zh' or 'en'.

    Returns:
        {"code": "200", "location": [{"name", "id", "lat", "lon", "adm1", "adm2", "country"}]}
        An empty list means nothing matched.
    """
    return await geo_api.city_lookup(location, adm, range, validate_number(number), validate_lang(lang))


@mcp.tool(annotations=READ_ONLY, output_schema=OUTPUT_POI)
async def poi_lookup(
    location: str,
    type: str = "scenic",
    city: str | None = None,
    number: int = 10,
    lang: Lang | None = None,
) -> dict:
    """Search points of interest (scenic spots, tide stations) near a place.

    Args:
        location: Place name (e.g. "Beijing"), LocationID, or 'lon,lat'.
        type: POI type code — "scenic" (attractions) or "TSTA" (tide stations).
            These are the only two types the API documents; other values return 400.
        city: Restrict the search to this city (name or LocationID).
        number: Maximum number of results, 1-20.
        lang: 'zh' or 'en'.

    Returns:
        {"code": "200", "poi": [{"name", "id", "lat", "lon", "type", "adm1", "adm2", "country"}]}
        Note: tide-station (TSTA) results depend on the API plan and region and
        frequently come back empty even when the request is valid.
    """
    return await geo_api.poi_lookup(
        location, type, city, validate_number(number), validate_lang(lang)
    )


@mcp.tool(annotations=READ_ONLY, output_schema=OUTPUT_POI)
async def poi_range(
    location: str,
    type: str = "scenic",
    radius: int = 5,
    number: int = 10,
    lang: Lang | None = None,
) -> dict:
    """Search points of interest within a radius of a coordinate.

    Args:
        location: 'lon,lat' coordinates (e.g. "116.41,39.92"). Required: this
            tool cannot take a LocationID.
        type: POI type code, e.g. "scenic", "TSTA".
        radius: Search radius in km, 1-50.
        number: Maximum number of results, 1-20.
        lang: 'zh' or 'en'.

    Returns:
        {"code": "200", "poi": [{"name", "id", "lat", "lon", "type", ...}]}
    """
    return await geo_api.poi_range(
        location, type, validate_radius(radius), validate_number(number), validate_lang(lang)
    )


@mcp.tool(annotations=READ_ONLY, output_schema=OUTPUT_TOP_CITY)
async def top_city(
    range: str | None = None,
    number: int = 10,
    lang: Lang | None = None,
) -> dict:
    """Most popular cities, globally or within one country.

    Args:
        range: ISO 3166 alpha-2 country code to restrict results (e.g. "cn", "us").
            Omit for the global list.
        number: Maximum number of cities, 1-20.
        lang: 'zh' or 'en'.

    Returns:
        {"code": "200", "topCityList": [{"name", "id", "lat", "lon", "adm1",
         "adm2", "country", "tz", ...}]} — ids can be passed to the weather tools.
    """
    return await geo_api.top_city(range, validate_number(number), validate_lang(lang))


# =============================================================================
# Weather tools
# =============================================================================


@mcp.tool(annotations=READ_ONLY, output_schema=OUTPUT_WEATHER_NOW)
async def weather_now(
    location: str,
    lang: Lang | None = None,
    unit: Unit | None = None,
    local_time: bool | None = None,
) -> dict:
    """Current conditions: temperature, feels-like, humidity, wind, pressure, visibility, UV.

    Args:
        location: LocationID (e.g. "101010100") or 'lon,lat' (e.g. "116.41,39.92").
        lang: 'zh' or 'en'.
        unit: 'm' metric (default) or 'i' imperial.
        local_time: Return times in the place's local time instead of UTC.

    Returns:
        {"location": "...", "now": {"observedAt", "temperature", "feelsLike",
         "temperatureUnit", "conditionCode", "conditionText", "humidity" (0-1),
         "wind": {"directionDegree", "directionCompass", "scale", "speed", "speedUnit"},
         "windGust", "precipitation": {"amount", "unit", "type", "intensity", "probability"},
         "pressure", "pressureUnit", "visibility", "visibilityUnit", "dewPoint",
         "cloudCover" (0-1), "uvIndex"}}
    """
    return await weather_api.weather_now(
        location, validate_lang(lang), validate_unit(unit), local_time
    )


@mcp.tool(annotations=READ_ONLY, output_schema=OUTPUT_WEATHER_DAILY)
async def weather_daily(
    location: str,
    days: Days = "7d",
    lang: Lang | None = None,
    unit: Unit | None = None,
    local_time: bool | None = None,
) -> dict:
    """Daily forecast with daytime/nighttime conditions and sun/moon times.

    Args:
        location: LocationID or 'lon,lat'.
        days: One of "3d", "7d", "10d", "15d", "30d". The API returns up to 30 days.
        lang: 'zh' or 'en'.
        unit: 'm' metric (default) or 'i' imperial.
        local_time: Return times in the place's local time instead of UTC.
            Dates are local calendar days by default; pass false for UTC instants.

    Returns:
        {"location": "...", "daily": [{"date", "tempMax", "tempMin", "tempAvg",
         "conditionDayCode", "conditionDayText", "conditionNightCode",
         "conditionNightText", "humidityDay", "precipitationDay", "precipitationNight",
         "windDay", "windNight", "uvIndexMax", "cloudCoverDay",
         "astro": {"sunrise", "sunset", "moonrise", "moonset", "moonPhase", ...}}]}
    """
    return await weather_api.weather_daily(
        location, days, validate_lang(lang), validate_unit(unit), local_time
    )


@mcp.tool(annotations=READ_ONLY, output_schema=OUTPUT_WEATHER_HOURLY)
async def weather_hourly(
    location: str,
    hours: Hours = "24h",
    lang: Lang | None = None,
    unit: Unit | None = None,
    local_time: bool | None = None,
) -> dict:
    """Hourly forecast.

    Args:
        location: LocationID or 'lon,lat'.
        hours: One of "24h", "72h", "168h". The API supports up to 240 hours.
        lang: 'zh' or 'en'.
        unit: 'm' metric (default) or 'i' imperial.
        local_time: Return times in the place's local time instead of UTC.

    Returns:
        {"location": "...", "hourly": [{"forecastTime", "temperature", "feelsLike",
         "conditionCode", "conditionText", "humidity", "wind", "windGust",
         "precipitation", "pressure", "visibility", "dewPoint", "cloudCover", "uvIndex"}]}
    """
    return await weather_api.weather_hourly(
        location, hours, validate_lang(lang), validate_unit(unit), local_time
    )


@mcp.tool(annotations=READ_ONLY, output_schema=OUTPUT_WEATHER_HISTORY)
async def weather_history(
    location_id: str,
    date: str,
    lang: Lang | None = None,
    unit: Unit | None = None,
) -> dict:
    """Observed weather for one past day (Time Machine, last 10 days).

    Args:
        location_id: LocationID from city_lookup (e.g. "101010100"). Coordinates
            are not accepted by this endpoint.
        date: 'yyyyMMdd', a date within the last 10 days and not today.
        lang: 'zh' or 'en'.
        unit: 'm' metric (default) or 'i' imperial.

    Returns:
        {"code": "200", "weatherDaily": {"date", "sunrise", "sunset", "tempMax",
         "tempMin", "humidity", "precip", "pressure", ...},
         "weatherHourly": [{"time", "temp", "icon", "text", "wind360", "windDir",
         "windScale", "windSpeed", "humidity", "precip", "pressure"}]}
    """
    return await history_api.weather_history(
        location_id, validate_date(date), validate_lang(lang), validate_unit(unit)
    )


@mcp.tool(annotations=READ_ONLY, output_schema=OUTPUT_ALERTS)
async def alerts_now(
    lat: float,
    lon: float,
    local_time: bool | None = None,
    lang: Lang | None = None,
) -> dict:
    """Official severe-weather alerts currently in effect at a point.

    Use this for typhoons, rainstorms, heat waves, gales, etc. An empty
    ``alerts`` list is a normal answer meaning no alert is active.

    Args:
        lat: Latitude, e.g. 39.92.
        lon: Longitude, e.g. 116.41.
        local_time: Return local times instead of UTC.
        lang: 'zh' or 'en'.

    Returns:
        {"location": "lon,lat", "zeroResult": bool, "count": int,
         "alerts": [{"id", "senderName", "issuedTime", "effectiveTime", "expireTime",
         "messageType" (alert|update|cancel), "eventType", "eventCode",
         "severity" (extreme|severe|moderate|minor|unknown), "urgency", "certainty",
         "color", "headline", "description", "instruction"}]}
    """
    return await alert_api.alerts_now(
        lat, lon, local_time, validate_lang(lang)
    )


# =============================================================================
# Minutely / indices / air quality tools
# =============================================================================


@mcp.tool(annotations=READ_ONLY, output_schema=OUTPUT_MINUTELY)
async def minutely_precipitation(location: str, lang: Lang | None = None) -> dict:
    """Minutely precipitation for the next 2 hours (China only).

    Args:
        location: 'lon,lat' coordinates (e.g. "116.41,39.92"). Required.
        lang: 'zh' or 'en'.

    Returns:
        {"code": "200", "summary": "short human-readable summary",
         "minutely": [{"fxTime", "precip", "type"}]}
    """
    return await minutely_api.minutely_precipitation(location, validate_lang(lang))


@mcp.tool(annotations=READ_ONLY, output_schema=OUTPUT_INDICES)
async def indices_forecast(
    location: str,
    type: str,
    days: IndicesDays = "1d",
    lang: Lang | None = None,
) -> dict:
    """Lifestyle indices: clothing, car wash, UV, sport, allergy and more.

    Args:
        location: LocationID or 'lon,lat'.
        type: Comma-separated index IDs 1-16, or "0" for all. 1=Sports,
            2=Car Wash, 3=Clothing, 4=Fishing, 5=UV, 6=Tourism, 7=Allergy,
            8=Comfort, 9=Cold/Flu, 10=Air Pollution Diffusion, 11=AC,
            12=Sunglasses, 13=Makeup, 14=Drying, 15=Traffic, 16=Sunscreen.
        days: "1d" or "3d".
        lang: 'zh' or 'en'.

    Returns:
        {"code": "200", "daily": [{"date", "type", "name", "level", "category", "text"}]}
    """
    return await minutely_api.indices_forecast(
        location, type, days, validate_lang(lang)
    )


@mcp.tool(annotations=READ_ONLY, output_schema=OUTPUT_AIR)
async def air_now(lat: float, lon: float, lang: Lang | None = None) -> dict:
    """Current air quality index and pollutant concentrations at a coordinate.

    Args:
        lat: Latitude, e.g. 39.92.
        lon: Longitude, e.g. 116.41.
        lang: 'zh' or 'en'.

    Returns:
        {"metadata": {...}, "indexes": [{"code", "name", "aqi", "level",
         "category", "primaryPollutant", "health"}], "pollutants": [...],
         "stations": [{"id", "name"}]}
    """
    return await minutely_api.air_now(
        validate_latitude(lat), validate_longitude(lon), validate_lang(lang)
    )


@mcp.tool(annotations=READ_ONLY, output_schema=OUTPUT_AIR_FORECAST)
async def air_hourly(
    lat: float,
    lon: float,
    local_time: bool | None = None,
    lang: Lang | None = None,
) -> dict:
    """Hourly air quality forecast for the next 24 hours.

    Args:
        lat: Latitude, e.g. 39.92.
        lon: Longitude, e.g. 116.41.
        local_time: Return local times instead of UTC.
        lang: 'zh' or 'en'.

    Returns:
        {"metadata": {...}, "hours": [{"forecastTime", "indexes": [...], "pollutants": [...]}]}
    """
    return await minutely_api.air_hourly(
        validate_latitude(lat), validate_longitude(lon), local_time, validate_lang(lang)
    )


@mcp.tool(annotations=READ_ONLY, output_schema=OUTPUT_AIR_FORECAST)
async def air_daily(
    lat: float,
    lon: float,
    local_time: bool | None = None,
    lang: Lang | None = None,
) -> dict:
    """Daily air quality forecast for the next 3 days.

    Args:
        lat: Latitude, e.g. 39.92.
        lon: Longitude, e.g. 116.41.
        local_time: Return local times instead of UTC.
        lang: 'zh' or 'en'.

    Returns:
        {"metadata": {...}, "days": [{"forecastStartTime", "forecastEndTime",
         "indexes": [...], "pollutants": [...]}]}
    """
    return await minutely_api.air_daily(
        validate_latitude(lat), validate_longitude(lon), local_time, validate_lang(lang)
    )


@mcp.tool(annotations=READ_ONLY, output_schema=OUTPUT_AIR)
async def air_station(location_id: str, lang: Lang | None = None) -> dict:
    """Air quality at a specific monitoring station.

    Args:
        location_id: Station LocationID, e.g. "P53763" (ids come from air_now's
            "stations" list).
        lang: 'zh' or 'en'.

    Returns:
        {"metadata": {...}, "indexes": [...], "pollutants": [{"code", "name",
         "fullName", "concentration": {"value", "unit"}}]}
    """
    return await minutely_api.air_station(validate_location_id(location_id), validate_lang(lang))


# =============================================================================
# Astronomy tools
# =============================================================================


@mcp.tool(annotations=READ_ONLY, output_schema=OUTPUT_ASTRONOMY)
async def astronomy_sun(location: str, date: str, lang: Lang | None = None) -> dict:
    """Sunrise and sunset for a date (within the next 60 days).

    Args:
        location: LocationID or 'lon,lat'.
        date: 'yyyyMMdd', e.g. "20261214".
        lang: 'zh' or 'en'.

    Returns:
        {"code": "200", "sunrise": "...", "sunset": "..."}
    """
    return await minutely_api.astronomy_sun(location, validate_date(date), validate_lang(lang))


@mcp.tool(annotations=READ_ONLY, output_schema=OUTPUT_ASTRONOMY)
async def astronomy_moon(location: str, date: str, lang: Lang | None = None) -> dict:
    """Moonrise, moonset and hourly moon phase for a date (within the next 60 days).

    Args:
        location: LocationID or 'lon,lat'.
        date: 'yyyyMMdd', e.g. "20261214".
        lang: 'zh' or 'en'.

    Returns:
        {"code": "200", "moonrise": "...", "moonset": "...",
         "moonPhase": [{"fxTime", "value", "name", "illumination", "icon"}]}
    """
    return await minutely_api.astronomy_moon(location, validate_date(date), validate_lang(lang))


@mcp.tool(annotations=READ_ONLY, output_schema=OUTPUT_ASTRONOMY)
async def solar_elevation_angle(
    location: str,
    date: str,
    time: str,
    tz: str,
    alt: float,
    lang: Lang | None = None,
) -> dict:
    """Solar elevation and azimuth angles at an instant.

    Args:
        location: 'lon,lat' coordinates (e.g. "116.41,39.92"). Required.
        date: 'yyyyMMdd', e.g. "20261214".
        time: 'HHmm' 24-hour, e.g. "1230".
        tz: UTC offset as '±HHmm', e.g. "0800" or "-0530".
        alt: Altitude above sea level in metres, -500 to 10000.
        lang: 'zh' or 'en'.

    Returns:
        {"code": "200", "solarElevationAngle": "...", "solarAzimuthAngle": "...",
         "solarHour": "...", "hourAngle": "..."}
    """
    return await minutely_api.solar_elevation_angle(
        location,
        validate_date(date),
        validate_time(time),
        validate_timezone(tz),
        validate_altitude(alt),
        validate_lang(lang),
    )


# =============================================================================
# Entry point
# =============================================================================


def main() -> None:
    if "--stdio" in sys.argv:
        mcp.run(transport="stdio")
        return

    from starlette.requests import Request
    from starlette.responses import JSONResponse

    @mcp.custom_route("/.well-known/health", methods=["GET"])
    async def health_check(request: Request) -> JSONResponse:
        return JSONResponse({"status": "ok"})

    # Configurable bind address: 127.0.0.1 by default so a quota-consuming
    # proxy is not exposed to the network unless asked for (MCP_HOST=0.0.0.0).
    mcp.run(
        transport="streamable-http",
        host=settings.host,
        port=settings.port,
        show_banner=True,
    )


if __name__ == "__main__":
    main()
