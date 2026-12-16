"""QWeather Weather API client.

Migrated from the deprecated v7 endpoints (shutdown 2027-08-01) to the current
weather v1 API. See https://dev.qweather.com/docs/api/weather/

v1 differences handled here:
  * Location is a lat/lon path pair, so a LocationID is resolved through
    ``/geo/v2/city/lookup`` first.
  * Values are nested ``{"value": 31.71, "unit": "°C"}`` objects rather than
    flat strings, and humidity/cloud cover are 0-1 fractions.
  * ``unit`` is a client-side concern: v1 always answers in SI, so imperial
    values are converted on the way out.
"""

from __future__ import annotations

import logging

from apis.base import (
    QWEATHER_DAILY_LIMIT,
    QWEATHER_HOURLY_LIMIT,
    QWeatherAPI,
    is_coordinate_location,
    normalize_coordinates,
    validate_lang,
    validate_location_id,
)

logger = logging.getLogger(__name__)

# QWeather v1 caps, documented at /docs/api/weather/. The daily forecast used
# to be capped at 10 days in this client even though the upstream endpoint has
# answered up to 30 days since it launched (verified live).
MAX_DAILY_DAYS = 30
MAX_HOURLY_HOURS = 240

KPH_PER_MPS = 3.6
MM_PER_INCH = 25.4
HPA_PER_INHG = 33.8639
METERS_PER_MILE = 1609.344


def _value_of(obj) -> float | None:
    """Extract the numeric value from a v1 ``{"value", "unit"}`` object."""
    if isinstance(obj, dict):
        value = obj.get("value")
        return value if isinstance(value, (int, float)) else None
    return obj if isinstance(obj, (int, float)) else None


class _Units:
    """Converts v1 SI values to the requested unit system."""

    def __init__(self, imperial: bool):
        self.imperial = imperial

    @property
    def temperature_unit(self) -> str:
        return "°F" if self.imperial else "°C"

    def temperature(self, obj) -> float | None:
        value = _value_of(obj)
        if value is None:
            return None
        return round(value * 9 / 5 + 32, 2) if self.imperial else round(value, 2)

    def speed(self, obj) -> float | None:
        value = _value_of(obj)
        if value is None:
            return None
        # v1 reports m/s; imperial speed is expressed in km/h so it stays
        # comparable with the legacy v7 API's windSpeed.
        return round(value * KPH_PER_MPS, 2) if self.imperial else round(value, 2)

    def pressure(self, obj) -> float | None:
        value = _value_of(obj)
        if value is None:
            return None
        return round(value / HPA_PER_INHG, 2) if self.imperial else round(value, 2)

    def visibility(self, obj) -> float | None:
        value = _value_of(obj)
        if value is None:
            return None
        return round(value / METERS_PER_MILE, 2) if self.imperial else round(value, 2)

    def precipitation(self, precip: dict | None) -> dict:
        precip = precip or {}
        amount = _value_of(precip.get("amount"))
        if amount is not None:
            amount = round(amount / MM_PER_INCH, 3) if self.imperial else round(amount, 2)
        intensity = _value_of(precip.get("intensity"))
        if intensity is not None:
            intensity = round(intensity / MM_PER_INCH, 3) if self.imperial else round(intensity, 2)
        return {
            "amount": amount,
            "unit": "in" if self.imperial else "mm",
            "intensity": intensity,
            "intensityUnit": "in/h" if self.imperial else "mm/h",
            "type": precip.get("type"),
            "probability": _value_of(precip.get("probability")),
        }

    @property
    def speed_unit(self) -> str:
        return "km/h" if self.imperial else "m/s"

    @property
    def pressure_unit(self) -> str:
        return "inHg" if self.imperial else "hPa"

    @property
    def visibility_unit(self) -> str:
        return "mi" if self.imperial else "m"

    def wind(self, wind: dict | None) -> dict:
        wind = wind or {}
        direction = wind.get("direction") or {}
        return {
            "directionDegree": direction.get("degree"),
            "directionCompass": direction.get("compass"),
            "scale": wind.get("scale"),
            "speed": self.speed(wind.get("speed")),
            "speedUnit": self.speed_unit,
        }


def _astro(astro: dict | None) -> dict:
    astro = astro or {}
    keys = (
        "sunrise",
        "sunset",
        "solarNoon",
        "civilDawn",
        "civilDusk",
        "moonrise",
        "moonset",
        "moonPhase",
    )
    return {key: astro.get(key) for key in keys}


def _attributions(data: dict) -> list[str]:
    """QWeather's data attribution strings; the licence asks to show them with the data."""
    metadata = data.get("metadata") or {}
    return list(metadata.get("attributions") or [])


class WeatherAPI(QWeatherAPI):
    """QWeather weather v1 — current conditions, daily and hourly forecasts.

    Docs: https://dev.qweather.com/docs/api/weather/
    """

    async def _resolve_location(self, location: str) -> tuple[str, float, float]:
        """Return (label, lat, lon) for a LocationID or 'lon,lat' pair."""
        if is_coordinate_location(location):
            lon_text, lat_text = normalize_coordinates(location).split(",")
            return f"{lon_text},{lat_text}", float(lat_text), float(lon_text)

        city_id = validate_location_id(location)
        data = await self._request("/geo/v2/city/lookup", {"location": city_id, "number": 1})
        results = data.get("location") or []
        if not results:
            raise ValueError(
                f"Could not resolve LocationID '{city_id}' to coordinates. "
                "Use city_lookup to find a valid LocationID, or pass 'lon,lat' coordinates."
            )
        match = results[0]
        return city_id, float(match["lat"]), float(match["lon"])

    async def weather_now(
        self, location: str, lang: str = None, unit: str = None, local_time: bool | None = None
    ) -> dict:
        """Get current conditions for a location.

        Docs: https://dev.qweather.com/docs/api/weather/weather-current/
        """
        units = _Units(unit == "i")
        label, lat, lon = await self._resolve_location(location)
        params = {}
        if local_time is not None:
            params["localTime"] = "true" if local_time else "false"
        lang = validate_lang(lang)
        if lang:
            params["lang"] = lang
        data = await self._request(f"/weather/v1/current/{lat}/{lon}", params)
        return {
            "location": label,
            "attributions": _attributions(data),
            "now": self._normalize_current(data, units),
        }

    @staticmethod
    def _normalize_current(data: dict, units: _Units) -> dict:
        condition = data.get("condition") or {}
        return {
            "observedAt": data.get("validTime"),
            "temperature": units.temperature(data.get("temperature")),
            "feelsLike": units.temperature(data.get("feelsLike")),
            "temperatureUnit": units.temperature_unit,
            "conditionCode": condition.get("code"),
            "conditionText": condition.get("text"),
            "humidity": _value_of(data.get("humidity")),
            "wind": units.wind(data.get("wind")),
            "windGust": units.speed(data.get("windGust")),
            "precipitation": units.precipitation(data.get("precipitation")),
            "pressure": units.pressure(data.get("pressure")),
            "pressureUnit": units.pressure_unit,
            "visibility": units.visibility(data.get("visibility")),
            "visibilityUnit": units.visibility_unit,
            "dewPoint": units.temperature(data.get("dewPoint")),
            "cloudCover": _value_of(data.get("cloudCover")),
            "uvIndex": data.get("uvIndex"),
        }

    async def weather_daily(
        self,
        location: str,
        days: str = "7d",
        lang: str = None,
        unit: str = None,
        local_time: bool | None = None,
    ) -> dict:
        """Get a daily forecast (1-``QWEATHER_DAILY_LIMIT`` days).

        Docs: https://dev.qweather.com/docs/api/weather/weather-daily-forecast/
        """
        units = _Units(unit == "i")
        count = _parse_count(days, "d", QWEATHER_DAILY_LIMIT, "days")
        label, lat, lon = await self._resolve_location(location)
        params = {"days": min(count, MAX_DAILY_DAYS)}
        # Forecast days are local calendar days (00:00 in the queried place).
        # The upstream returns them as UTC instants unless asked otherwise, so
        # `forecastStartTime[:10]` would be the previous date east of Greenwich
        # (e.g. 2026-12-15T16:00Z for Beijing's 2026-12-16). Request local time
        # unless the caller explicitly wants UTC.
        params["localTime"] = "false" if local_time is False else "true"
        lang = validate_lang(lang)
        if lang:
            params["lang"] = lang
        data = await self._request(f"/weather/v1/daily/{lat}/{lon}", params)
        return {
            "location": label,
            "attributions": _attributions(data),
            "daily": [self._normalize_daily(day, units) for day in data.get("days", [])],
        }

    @staticmethod
    def _normalize_daily(day: dict, units: _Units) -> dict:
        daytime = day.get("daytime") or {}
        nighttime = day.get("nighttime") or {}
        day_condition = daytime.get("condition") or {}
        night_condition = nighttime.get("condition") or {}
        return {
            "date": (day.get("forecastStartTime") or "")[:10],
            "forecastStartTime": day.get("forecastStartTime"),
            "forecastEndTime": day.get("forecastEndTime"),
            "tempMax": units.temperature(day.get("temperatureMax")),
            "tempMin": units.temperature(day.get("temperatureMin")),
            "tempAvg": units.temperature(day.get("temperatureAvg")),
            "temperatureUnit": units.temperature_unit,
            "conditionDayCode": day_condition.get("code"),
            "conditionDayText": day_condition.get("text"),
            "conditionNightCode": night_condition.get("code"),
            "conditionNightText": night_condition.get("text"),
            "humidityDay": _value_of(daytime.get("humidity")),
            "humidityNight": _value_of(nighttime.get("humidity")),
            "precipitationDay": units.precipitation(daytime.get("precipitation")),
            "precipitationNight": units.precipitation(nighttime.get("precipitation")),
            "windDay": units.wind(daytime.get("wind")),
            "windNight": units.wind(nighttime.get("wind")),
            "windGustMaxDay": units.speed(daytime.get("windGustMax")),
            "windGustMaxNight": units.speed(nighttime.get("windGustMax")),
            "uvIndexMax": day.get("uvIndexMax"),
            "cloudCoverDay": _value_of(daytime.get("cloudCover")),
            "astro": _astro(day.get("astro")),
        }

    async def weather_hourly(
        self,
        location: str,
        hours: str = "24h",
        lang: str = None,
        unit: str = None,
        local_time: bool | None = None,
    ) -> dict:
        """Get an hourly forecast (1-``QWEATHER_HOURLY_LIMIT`` hours).

        Docs: https://dev.qweather.com/docs/api/weather/weather-hourly-forecast/
        """
        units = _Units(unit == "i")
        count = _parse_count(hours, "h", QWEATHER_HOURLY_LIMIT, "hours")
        label, lat, lon = await self._resolve_location(location)
        params = {"hours": count}
        if local_time is not None:
            params["localTime"] = "true" if local_time else "false"
        lang = validate_lang(lang)
        if lang:
            params["lang"] = lang
        data = await self._request(f"/weather/v1/hourly/{lat}/{lon}", params)
        return {
            "location": label,
            "attributions": _attributions(data),
            "hourly": [self._normalize_hourly(hour, units) for hour in data.get("hours", [])],
        }

    @staticmethod
    def _normalize_hourly(hour: dict, units: _Units) -> dict:
        condition = hour.get("condition") or {}
        return {
            "forecastTime": hour.get("forecastTime"),
            "temperature": units.temperature(hour.get("temperature")),
            "feelsLike": units.temperature(hour.get("feelsLike")),
            "temperatureUnit": units.temperature_unit,
            "conditionCode": condition.get("code"),
            "conditionText": condition.get("text"),
            "humidity": _value_of(hour.get("humidity")),
            "wind": units.wind(hour.get("wind")),
            "windGust": units.speed(hour.get("windGust")),
            "precipitation": units.precipitation(hour.get("precipitation")),
            "pressure": units.pressure(hour.get("pressure")),
            "pressureUnit": units.pressure_unit,
            "visibility": units.visibility(hour.get("visibility")),
            "visibilityUnit": units.visibility_unit,
            "dewPoint": units.temperature(hour.get("dewPoint")),
            "cloudCover": _value_of(hour.get("cloudCover")),
            "uvIndex": hour.get("uvIndex"),
        }


def _parse_count(value, suffix: str, limit: int, label: str) -> int:
    """Parse '7d'/'24h' (or a bare int) into a bounded count."""
    raw = value[: -len(suffix)] if isinstance(value, str) and value.endswith(suffix) else value
    try:
        count = int(raw)
    except (TypeError, ValueError):
        raise ValueError(
            f"Invalid {label}: '{value}'. Expected a number of {label} such as "
            f"'3{suffix}' or '7{suffix}'."
        ) from None
    if not (1 <= count <= limit):
        raise ValueError(f"{label} must be between 1 and {limit}, got {count}")
    return count
