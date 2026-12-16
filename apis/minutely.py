"""QWeather minutely precipitation, weather indices and astronomy clients.

These still use live endpoints (they are *not* on the deprecated v7 list — only
``/v7/weather/*``, ``/v7/grid-weather/*``, ``/v7/warning/now``, ``/v7/air/*``
and ``/v7/solar-radiation/*`` are).

Docs: https://dev.qweather.com/docs/api/
"""

from __future__ import annotations

import logging

from apis.base import (
    QWeatherAPI,
    is_coordinate_location,
    normalize_coordinates,
    validate_lang,
    validate_latitude,
    validate_location_id,
    validate_longitude,
)

logger = logging.getLogger(__name__)


def _location(value: str) -> str:
    """Canonicalize a location: rounded coordinates or a validated LocationID."""
    if is_coordinate_location(value):
        return normalize_coordinates(value)
    return validate_location_id(value)


class MinutelyAPI(QWeatherAPI):
    """QWeather minutely precipitation, air quality and astronomy APIs.

    Docs: https://dev.qweather.com/docs/api/
    """

    async def minutely_precipitation(self, location: str, lang: str = None) -> dict:
        """Minutely precipitation for the next 2 hours (China only).

        Docs: https://dev.qweather.com/docs/api/minutely/minutely-precipitation/
        """
        params = {"location": normalize_coordinates(location)}
        lang = validate_lang(lang)
        if lang:
            params["lang"] = lang
        return await self._request("/v7/minutely/5m", params)

    async def indices_forecast(
        self, location: str, type: str, days: str = "1d", lang: str = None
    ) -> dict:
        """Weather indices (clothing, car wash, UV, ...).

        Docs: https://dev.qweather.com/docs/api/indices/indices-forecast/
        """
        if not (isinstance(type, str) and type.strip()):
            raise ValueError("type is required, e.g. '3' for the clothing index or '1,2,3'")
        type_ids = [part.strip() for part in type.split(",") if part.strip()]
        # 0 = all index types (16). It must be passed alone.
        if not all(part.isdigit() and 0 <= int(part) <= 16 for part in type_ids):
            raise ValueError(
                f"Invalid index type(s): '{type}'. Use comma-separated IDs from 1 to 16, "
                "or 0 for all types (0 cannot be combined). "
                "(1=Sports, 2=Car Wash, 3=Clothing, 4=Fishing, 5=UV, ...)."
            )
        if "0" in type_ids and len(type_ids) > 1:
            raise ValueError("type=0 (all indices) cannot be combined with other type IDs")
        if days not in ("1d", "3d"):
            raise ValueError(f"Invalid days value: '{days}'. Must be '1d' or '3d'")
        params = {"location": _location(location), "type": ",".join(type_ids)}
        lang = validate_lang(lang)
        if lang:
            params["lang"] = lang
        return await self._request(f"/v7/indices/{days}", params)

    async def air_now(self, lat: float, lon: float, lang: str = None) -> dict:
        """Current air quality for coordinates.

        Docs: https://dev.qweather.com/docs/api/air-quality/air-current/
        """
        lat, lon = validate_latitude(lat), validate_longitude(lon)
        params = {}
        lang = validate_lang(lang)
        if lang:
            params["lang"] = lang
        return await self._request(f"/airquality/v1/current/{lat}/{lon}", params)

    async def air_hourly(
        self, lat: float, lon: float, local_time: bool | None = None, lang: str = None
    ) -> dict:
        """Hourly air quality forecast for the next 24 hours.

        Docs: https://dev.qweather.com/docs/api/air-quality/air-hourly-forecast/
        """
        lat, lon = validate_latitude(lat), validate_longitude(lon)
        params = {}
        if local_time is not None:
            params["localTime"] = "true" if local_time else "false"
        lang = validate_lang(lang)
        if lang:
            params["lang"] = lang
        return await self._request(f"/airquality/v1/hourly/{lat}/{lon}", params)

    async def air_daily(
        self, lat: float, lon: float, local_time: bool | None = None, lang: str = None
    ) -> dict:
        """Daily air quality forecast for the next 3 days.

        Docs: https://dev.qweather.com/docs/api/air-quality/air-daily-forecast/
        """
        lat, lon = validate_latitude(lat), validate_longitude(lon)
        params = {}
        if local_time is not None:
            params["localTime"] = "true" if local_time else "false"
        lang = validate_lang(lang)
        if lang:
            params["lang"] = lang
        return await self._request(f"/airquality/v1/daily/{lat}/{lon}", params)

    async def air_station(self, location_id: str, lang: str = None) -> dict:
        """Air quality for a specific monitoring station.

        Docs: https://dev.qweather.com/docs/api/air-quality/air-station/
        """
        params = {}
        lang = validate_lang(lang)
        if lang:
            params["lang"] = lang
        return await self._request(f"/airquality/v1/station/{validate_location_id(location_id)}", params)

    async def astronomy_sun(self, location: str, date: str, lang: str = None) -> dict:
        """Sunrise and sunset times.

        Docs: https://dev.qweather.com/docs/api/astronomy/sunrise-sunset/
        """
        params = {"location": _location(location), "date": date}
        lang = validate_lang(lang)
        if lang:
            params["lang"] = lang
        return await self._request("/v7/astronomy/sun", params)

    async def astronomy_moon(self, location: str, date: str, lang: str = None) -> dict:
        """Moonrise, moonset and hourly moon phase.

        Docs: https://dev.qweather.com/docs/api/astronomy/moon-and-moon-phase/
        """
        params = {"location": _location(location), "date": date}
        lang = validate_lang(lang)
        if lang:
            params["lang"] = lang
        return await self._request("/v7/astronomy/moon", params)

    async def solar_elevation_angle(
        self, location: str, date: str, time: str, tz: str, alt: float, lang: str = None
    ) -> dict:
        """Solar elevation and azimuth angles for a time point.

        Docs: https://dev.qweather.com/docs/api/astronomy/solar-elevation-angle/
        """
        params = {
            "location": normalize_coordinates(location),
            "date": date,
            "time": time,
            "tz": tz,
            "alt": alt,
        }
        lang = validate_lang(lang)
        if lang:
            params["lang"] = lang
        return await self._request("/v7/astronomy/solar-elevation-angle", params)
