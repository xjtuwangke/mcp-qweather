"""QWeather Time Machine client — historical weather for the last 10 days.

Docs: https://dev.qweather.com/docs/api/time-machine/
"""

from __future__ import annotations

import logging

from apis.base import QWeatherAPI, validate_lang, validate_location_id

logger = logging.getLogger(__name__)


class HistoryAPI(QWeatherAPI):
    """QWeather Time Machine (``/v7/historical/weather``).

    The endpoint only accepts a LocationID (not coordinates) and a date within
    the last 10 days, excluding today.
    """

    async def weather_history(
        self,
        location_id: str,
        date: str,
        lang: str = None,
        unit: str = None,
    ) -> dict:
        """Historical weather for one past day.

        Docs: https://dev.qweather.com/docs/api/time-machine/time-machine-weather/
        """
        params = {"location": validate_location_id(location_id), "date": date}
        lang = validate_lang(lang)
        if lang:
            params["lang"] = lang
        if unit:
            params["unit"] = unit
        return await self._request("/v7/historical/weather", params)
