"""QWeather weather alert client.

The v7 alert endpoint (``/v7/warning/now``) was shut down on 2026-10-01 and
replaced by ``/weatheralert/v1/current/{lat}/{lon}``, which follows the CAP
(Conditional Access Provider) vocabulary for severity, urgency and certainty.

Docs: https://dev.qweather.com/docs/api/warning/
"""

from __future__ import annotations

import logging

from apis.base import QWeatherAPI, validate_lang, validate_latitude, validate_longitude

logger = logging.getLogger(__name__)


def _one_of(value, allowed: tuple[str, ...]) -> str:
    """Vendor warns these value sets may gain members; never fail on a new one."""
    return value if value in allowed else (value or "unknown")


SEVERITY_LEVELS = ("extreme", "severe", "moderate", "minor", "unknown")
URGENCY_LEVELS = ("immediate", "expected", "future", "past", "unknown")
CERTAINTY_LEVELS = ("observed", "likely", "possible", "unlikely", "unknown")
MESSAGE_TYPES = ("alert", "update", "cancel")


class AlertAPI(QWeatherAPI):
    """QWeather weather alerts (weatheralert v1).

    Docs: https://dev.qweather.com/docs/api/warning/
    """

    async def alerts_now(
        self,
        lat: float,
        lon: float,
        local_time: bool | None = None,
        lang: str = None,
    ) -> dict:
        """Get the official severe-weather alerts currently in effect at a point.

        Docs: https://dev.qweather.com/docs/api/warning/weather-alert/

        An empty ``alerts`` list is a normal, successful answer: it means no
        alert is in effect for that location.
        """
        lat = validate_latitude(lat)
        lon = validate_longitude(lon)
        params = {}
        if local_time is not None:
            params["localTime"] = "true" if local_time else "false"
        lang = validate_lang(lang)
        if lang:
            params["lang"] = lang

        data = await self._request(f"/weatheralert/v1/current/{lat}/{lon}", params)
        metadata = data.get("metadata") or {}
        alerts = [self._normalize_alert(alert) for alert in data.get("alerts") or []]
        return {
            "location": f"{lon},{lat}",
            "attributions": list(metadata.get("attributions") or []),
            "zeroResult": bool(metadata.get("zeroResult", not alerts)),
            "alerts": alerts,
            "count": len(alerts),
        }

    @staticmethod
    def _normalize_alert(alert: dict) -> dict:
        message_type = alert.get("messageType") or {}
        event_type = alert.get("eventType") or {}
        color = alert.get("color") or {}
        return {
            "id": alert.get("id"),
            "senderName": alert.get("senderName"),
            "issuedTime": alert.get("issuedTime"),
            "effectiveTime": alert.get("effectiveTime"),
            "onsetTime": alert.get("onsetTime"),
            "expireTime": alert.get("expireTime"),
            "messageType": _one_of(message_type.get("code"), MESSAGE_TYPES),
            "supersedes": message_type.get("supersedes") or [],
            "eventType": event_type.get("name"),
            "eventCode": event_type.get("code"),
            "severity": _one_of(alert.get("severity"), SEVERITY_LEVELS),
            "urgency": _one_of(alert.get("urgency"), URGENCY_LEVELS),
            "certainty": _one_of(alert.get("certainty"), CERTAINTY_LEVELS),
            "color": color.get("code"),
            "icon": alert.get("icon"),
            "headline": alert.get("headline"),
            "description": alert.get("description"),
            "criteria": alert.get("criteria"),
            "responseTypes": alert.get("responseTypes") or [],
            "instruction": alert.get("instruction"),
        }
