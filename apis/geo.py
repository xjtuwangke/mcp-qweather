"""QWeather GeoAPI — city and POI search.

Docs: https://dev.qweather.com/docs/api/geoapi/
"""

from __future__ import annotations

import logging

from apis.base import (
    QWeatherAPI,
    is_coordinate_location,
    normalize_coordinates,
    validate_lang,
    validate_location_id,
    validate_number,
    validate_radius,
)

logger = logging.getLogger(__name__)


def _search_term(value: str) -> str:
    """Canonicalize a *search* location.

    City search accepts a free-text place name ("Xi'an", "São Paulo"), a
    LocationID, or coordinates — so a name must NOT be rejected as an invalid ID.
    Coordinates are still rounded; names are passed through trimmed.
    """
    if not isinstance(value, str) or not value.strip():
        raise ValueError("location must be a place name, a LocationID, or 'lon,lat' coordinates")
    if is_coordinate_location(value):
        return normalize_coordinates(value)
    return value.strip()


def _location(value: str) -> str:
    """Canonicalize a location that must be a LocationID or coordinates (POI lookups)."""
    if is_coordinate_location(value):
        return normalize_coordinates(value)
    return validate_location_id(value)


def _city_hint(value: str) -> str:
    """The ``city`` filter accepts a city name or a LocationID."""
    value = (value or "").strip()
    if not value:
        raise ValueError("city filter must not be empty; omit it to search everywhere")
    return value


class GeoAPI(QWeatherAPI):
    """QWeather GeoAPI — city search and POI search.

    Docs: https://dev.qweather.com/docs/api/geoapi/
    """

    async def city_lookup(
        self,
        location: str,
        adm: str = None,
        range: str = None,
        number: int = 10,
        lang: str = None,
    ) -> dict:
        """Search cities by name, LocationID or coordinates.

        Docs: https://dev.qweather.com/docs/api/geoapi/city-lookup/
        """
        params = {"location": _search_term(location), "number": validate_number(number)}
        if adm:
            params["adm"] = adm.strip()
        if range:
            from apis.base import validate_country_code

            params["range"] = validate_country_code(range)
        lang = validate_lang(lang)
        if lang:
            params["lang"] = lang
        return await self._request("/geo/v2/city/lookup", params)

    async def poi_lookup(
        self,
        location: str,
        type: str,
        city: str = None,
        number: int = 10,
        lang: str = None,
    ) -> dict:
        """Search points of interest by location.

        Docs: https://dev.qweather.com/docs/api/geoapi/poi-lookup/
        """
        params = {
            "location": _location(location),
            "type": type,
            "number": validate_number(number),
        }
        if city:
            params["city"] = _city_hint(city)
        lang = validate_lang(lang)
        if lang:
            params["lang"] = lang
        return await self._request("/geo/v2/poi/lookup", params)

    async def top_city(
        self,
        range: str = None,
        number: int = 10,
        lang: str = None,
    ) -> dict:
        """Popular cities, optionally restricted to a country.

        Docs: https://dev.qweather.com/docs/api/geoapi/top-city/
        """
        params = {"number": validate_number(number)}
        if range:
            from apis.base import validate_country_code

            params["range"] = validate_country_code(range)
        lang = validate_lang(lang)
        if lang:
            params["lang"] = lang
        return await self._request("/geo/v2/city/top", params)

    async def poi_range(
        self,
        location: str,
        type: str,
        radius: int = 5,
        number: int = 10,
        lang: str = None,
    ) -> dict:
        """Search points of interest within a radius of coordinates.

        Docs: https://dev.qweather.com/docs/api/geoapi/poi-range/
        """
        params = {
            "location": normalize_coordinates(location),
            "type": type,
            "radius": validate_radius(radius),
            "number": validate_number(number),
        }
        lang = validate_lang(lang)
        if lang:
            params["lang"] = lang
        return await self._request("/geo/v2/poi/range", params)
