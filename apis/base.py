"""QWeather API base client: JWT authentication, HTTP handling, validators.

Validation helpers are pure functions that either raise ``ValueError`` with an
actionable message or return a *normalized* value. Callers must always use the
return value — that is what makes normalization (coordinate rounding, language
aliases) take effect.
"""

from __future__ import annotations

import asyncio
import logging
import re
import time
from datetime import datetime
from pathlib import Path

import httpx
import jwt

from config import require_credentials, settings

logger = logging.getLogger(__name__)


class QWeatherAPIError(Exception):
    """Exception raised when the QWeather API returns an error.

    References:
        https://dev.qweather.com/docs/resource/error-code/
    """

    def __init__(self, code: str, message: str | None = None):
        self.code = code
        self.message = message or self._default_message(code)
        self.hint = self._hint(code)
        super().__init__(f"QWeather API error {self.code}: {self.message}{self.hint}")

    @staticmethod
    def _default_message(code: str) -> str:
        # QWeather uses two error code formats:
        # v1: a ``code`` field in the body (200=ok, 204=no data, 400+=error)
        # v2: HTTP status codes with an ``error`` object in the body
        # See: https://dev.qweather.com/docs/resource/error-code/
        error_messages = {
            "200": "Request successful",
            "204": "No data for the requested location",
            "400": "Bad request — invalid or missing parameter, unsupported location, or data unavailable",
            "401": "Authentication failed — check API key/credentials",
            "402": "Over quota — API call limit exceeded",
            "403": "Access denied — no permission, no credit, overdue payment, security restriction, or invalid host",
            "404": "Unknown location or endpoint",
            "429": "Too many requests — rate limited (QPM exceeded or monthly limit reached)",
            "500": "Internal server error — QWeather service unavailable",
        }
        return error_messages.get(code, f"Unknown error (code: {code})")

    @staticmethod
    def _hint(code: str) -> str:
        """Actionable next step for the agent, empty when there is nothing useful to add."""
        hints = {
            "204": " — return an empty result to the user instead of retrying.",
            "400": " — verify the location value; do not retry the same request unchanged.",
            "401": " — this is a server-side credential problem; tell the user to check "
                   "QWEATHER_KEY_ID / QWEATHER_PROJECT_ID / the private key.",
            "402": " — the account quota is exhausted; tell the user. Do not retry.",
            "403": " — the account lacks permission or credit; tell the user. Do not retry.",
            "404": " — the location or endpoint does not exist; try city_lookup to resolve it.",
            "429": " — stop calling this tool, report the rate limit to the user, and retry later.",
        }
        return hints.get(code, "")


QWEATHER_VALID_DAYS = ("3d", "7d", "10d", "15d", "30d")
QWEATHER_VALID_HOURS = ("24h", "72h", "168h")
QWEATHER_VALID_INDICES_DAYS = ("1d", "3d")

# New v1 weather API takes integer day/hour counts. Upstream caps are 10 days and
# 240 hours, but 15d/30d daily and 168h hourly are kept working for callers that
# already pass the legacy v7 spellings.
QWEATHER_DAILY_LIMIT = 30
QWEATHER_HOURLY_LIMIT = 240

LANG_ALIASES = {
    "zh": "zh",
    "zh-hans": "zh",
    "zh-cn": "zh",
    "zh-sg": "zh",
    "zh-hant": "zh",
    "zh-tw": "zh",
    "zh-hk": "zh",
    "en": "en",
    "en-us": "en",
    "en-gb": "en",
}

LOCATION_ID_DOC = (
    "LocationID (unique place identifier, e.g. '101010100' for Beijing, "
    "obtained from city_lookup tool)."
)

COORDINATES_DOC = (
    "Coordinates in longitude,latitude format (decimal, up to 2 decimal places, "
    "e.g. '116.41,39.92')."
)

ADM_DOC = (
    "Upper administrative district (adm1=province/state, adm2=city). "
    "Example: 'Beijing', 'Guangdong', 'Shaanxi'."
)

RANGE_DOC = "Country code (ISO 3166 alpha-2). Example: 'cn', 'us', 'jp'."


# ---------------------------------------------------------------------------
# Validators — each returns the normalized value the caller must use.
# ---------------------------------------------------------------------------


def validate_lang(lang: str | None = None) -> str | None:
    """Normalize a language tag to 'zh' or 'en'.

    An unknown language raises instead of silently falling back to English,
    which used to make a typo look like an empty/English response.
    """
    if lang is None or lang == "":
        return None
    normalized = lang.strip().lower()
    if normalized not in LANG_ALIASES:
        raise ValueError(
            f"Unsupported language '{lang}'. Use 'zh' (Chinese) or 'en' (English)."
        )
    return LANG_ALIASES[normalized]


def validate_coordinates(value: str) -> tuple[float, float]:
    """Validate 'lon,lat' and return it rounded to 2 decimals (QWeather's maximum)."""
    if not isinstance(value, str):
        raise ValueError(
            f"Invalid coordinates: expected a 'lon,lat' string, got {type(value).__name__}"
        )
    pattern = r"^(-?\d{1,3}(?:\.\d*)?),(-?\d{1,2}(?:\.\d*)?)$"
    match = re.match(pattern, value.strip())
    if not match:
        raise ValueError(
            f"Invalid coordinates format: '{value}'. Expected 'lon,lat' (e.g. '116.41,39.92')"
        )
    lon, lat = round(float(match.group(1)), 2), round(float(match.group(2)), 2)
    if not (-180 <= lon <= 180):
        raise ValueError(f"Longitude must be between -180 and 180, got {lon}")
    if not (-90 <= lat <= 90):
        raise ValueError(f"Latitude must be between -90 and 90, got {lat}")
    return lon, lat


def normalize_coordinates(value: str) -> str:
    """Validate coordinates and return the canonical 'lon,lat' string."""
    lon, lat = validate_coordinates(value)
    return f"{lon},{lat}"


def validate_location_id(value: str) -> str:
    """Validate a LocationID (alphanumeric, e.g. '101010100', 'P53763')."""
    if not value or not isinstance(value, str) or not re.match(r"^[A-Za-z0-9]+$", value.strip()):
        raise ValueError(
            f"Invalid LocationID: '{value}'. Expected an alphanumeric ID "
            "(e.g. '101010100', 'P53763'). Use city_lookup to resolve it."
        )
    return value.strip()


def validate_country_code(value: str) -> str:
    """Validate an ISO 3166 alpha-2 country code."""
    if not re.match(r"^[A-Za-z]{2}$", value.strip()):
        raise ValueError(
            f"Invalid country code: '{value}'. Expected ISO 3166 alpha-2 code (e.g. 'cn', 'us', 'jp')"
        )
    return value.strip().lower()


def validate_days(value: str, valid: tuple = QWEATHER_VALID_DAYS) -> str:
    """Validate a forecast-days token such as '7d'."""
    if value not in valid:
        raise ValueError(f"Invalid days value: '{value}'. Must be one of {valid}")
    return value


def validate_hours(value: str, valid: tuple = QWEATHER_VALID_HOURS) -> str:
    """Validate a forecast-hours token such as '24h'."""
    if value not in valid:
        raise ValueError(f"Invalid hours value: '{value}'. Must be one of {valid}")
    return value


def validate_date(value: str) -> str:
    """Validate a date in yyyyMMdd format."""
    if not re.match(r"^\d{8}$", value or ""):
        raise ValueError(f"Invalid date format: '{value}'. Expected 'yyyyMMdd' (e.g. '20260201')")
    try:
        datetime.strptime(value, "%Y%m%d")
    except ValueError as exc:
        raise ValueError(f"Invalid date: '{value}'. Not a valid calendar date") from exc
    return value


def validate_time(value: str) -> str:
    """Validate a time in HHmm format (24-hour)."""
    if not re.match(r"^\d{4}$", value or ""):
        raise ValueError(f"Invalid time format: '{value}'. Expected 'HHmm' (e.g. '1230')")
    hours, minutes = int(value[:2]), int(value[2:])
    if not (0 <= hours <= 23 and 0 <= minutes <= 59):
        raise ValueError(f"Invalid time: '{value}'. Hours must be 0-23, minutes 0-59")
    return value


def validate_timezone(value: str) -> str:
    """Validate a timezone offset in ±HHmm format."""
    match = re.match(r"^([+-])?(\d{4})$", value.strip())
    if not match:
        raise ValueError(
            f"Invalid timezone format: '{value}'. Expected '±HHmm' (e.g. '+0800', '-0530')"
        )
    sign = match.group(1)
    digits = match.group(2)
    hours, minutes = int(digits[:2]), int(digits[2:])
    if not (0 <= hours <= 23 and 0 <= minutes <= 59):
        raise ValueError(f"Invalid timezone: '{value}'. Hours must be 0-23, minutes 0-59")
    if sign == "-" and hours == 0 and minutes == 0:
        raise ValueError(f"Invalid timezone: '{value}'. Negative zero is not valid")
    return value.strip()


def _validate_int(value: object, label: str, min_val: int, max_val: int, suffix: str = "") -> int:
    # bool is an int subclass; reject it so True does not silently mean 1.
    if isinstance(value, bool) or not isinstance(value, int):
        raise ValueError(f"{label} must be an integer, got {value!r}")
    if not (min_val <= value <= max_val):
        raise ValueError(f"{label} must be between {min_val}{suffix} and {max_val}{suffix}, got {value}{suffix}")
    return value


def validate_number(value: int, min_val: int = 1, max_val: int = 20) -> int:
    """Validate the result-count parameter."""
    return _validate_int(value, "Number", min_val, max_val)


def validate_radius(value: int, min_val: int = 1, max_val: int = 50) -> int:
    """Validate the search radius in km."""
    return _validate_int(value, "Radius", min_val, max_val, "km")


def validate_unit(value: str | None) -> str | None:
    """Validate the unit system parameter ('m' metric or 'i' imperial)."""
    if value is None or value == "":
        return None
    value_lower = value.lower()
    if value_lower not in ("m", "i"):
        raise ValueError(f"Invalid unit: '{value}'. Must be 'm' (metric) or 'i' (imperial)")
    return value_lower


def validate_altitude(value: float) -> float:
    """Validate altitude in meters."""
    if not (-500 <= value <= 10000):
        raise ValueError(f"Altitude must be between -500m and 10000m, got {value}m")
    return round(value)


def is_coordinate_location(value: str) -> bool:
    """Return True when the value parses as 'lon,lat' coordinates."""
    try:
        validate_coordinates(value)
        return True
    except (ValueError, TypeError):
        return False


def validate_latitude(lat: float) -> float:
    """Validate latitude, rounded to 2 decimal places."""
    lat_rounded = round(lat, 2)
    if not (-90 <= lat_rounded <= 90):
        raise ValueError(f"Latitude must be between -90 and 90, got {lat}")
    return lat_rounded


def validate_longitude(lon: float) -> float:
    """Validate longitude, rounded to 2 decimal places."""
    lon_rounded = round(lon, 2)
    if not (-180 <= lon_rounded <= 180):
        raise ValueError(f"Longitude must be between -180 and 180, got {lon}")
    return lon_rounded


# ---------------------------------------------------------------------------
# Client
# ---------------------------------------------------------------------------


class QWeatherAPI:
    """Base class for QWeather API clients.

    Best practices implemented:
      - One JWT per credential set, cached process-wide for 15 min and refreshed
        before expiry
      - Gzip compression enabled on all requests
      - Shared httpx client with connection pooling and a timeout
      - Both v1 and v2 error code formats handled, with agent-actionable hints

    References:
      https://dev.qweather.com/docs/configuration/authentication/
      https://dev.qweather.com/docs/best-practices/cache/
      https://dev.qweather.com/docs/best-practices/no-assumptions/
      https://dev.qweather.com/docs/resource/error-code/
    """

    # Class-level cache: all API instances share one token and one private key.
    _jwt_token: str | None = None
    _jwt_expiry: float = 0
    _private_key = None

    def __init__(self, api_host: str | None = None, *, require_credentials_: bool = True):
        self.api_host = (api_host or settings.qweather_api_host).rstrip("/")
        if require_credentials_:
            require_credentials()

    def _load_private_key(self):
        """Load the Ed25519 private key once per process."""
        if QWeatherAPI._private_key is None:
            from cryptography.hazmat.primitives.serialization import load_pem_private_key

            private_key_bytes = Path(settings.private_key_path).read_bytes()
            QWeatherAPI._private_key = load_pem_private_key(private_key_bytes, password=None)
        return QWeatherAPI._private_key

    async def generate_jwt(self) -> str:
        """Generate (or reuse) a JWT for QWeather API authentication.

        EdDSA (Ed25519) signing, 15 minute expiry, cached until 60 s before expiry.

        Note: PyJWT adds ``typ: JWT`` to the header. This is compliant with
        QWeather's current JWT spec and is a reserved field.

        References:
            https://dev.qweather.com/docs/configuration/authentication/#json-web-token
        """
        now = time.time()
        if QWeatherAPI._jwt_token and now < QWeatherAPI._jwt_expiry - 60:
            return QWeatherAPI._jwt_token

        private_key = self._load_private_key()

        def _build_token():
            return jwt.encode(
                {"iat": int(now) - 30, "exp": int(now) + 900, "sub": settings.project_id},
                private_key,
                algorithm="EdDSA",
                headers={"alg": "EdDSA", "kid": settings.key_id},
            )

        # asyncio.Lock is created lazily: the module may be imported outside a loop.
        lock = getattr(QWeatherAPI, "_jwt_lock", None)
        if lock is None:
            lock = QWeatherAPI._jwt_lock = asyncio.Lock()
        async with lock:
            if QWeatherAPI._jwt_token and time.time() < QWeatherAPI._jwt_expiry - 60:
                return QWeatherAPI._jwt_token
            QWeatherAPI._jwt_token = await asyncio.to_thread(_build_token)
            QWeatherAPI._jwt_expiry = int(now) + 900
        return QWeatherAPI._jwt_token

    def _get_http_client(self) -> httpx.AsyncClient:
        from apis import get_shared_http_client

        return get_shared_http_client()

    async def close(self):
        from apis import close_shared_http_client

        await close_shared_http_client()

    async def _request(self, path: str, params: dict) -> dict:
        url = f"{self.api_host}{path}"
        token = await self.generate_jwt()
        headers = {"Authorization": f"Bearer {token}"}
        logger.debug("GET %s params=%s", url, params)
        client = self._get_http_client()
        try:
            response = await client.get(url, headers=headers, params=params)
        except httpx.TimeoutException as exc:
            raise QWeatherAPIError(
                code="timeout",
                message="the QWeather API did not respond in time",
            ) from exc
        except httpx.HTTPError as exc:
            raise QWeatherAPIError(
                code="network",
                message=f"could not reach the QWeather API ({exc.__class__.__name__})",
            ) from exc

        logger.debug(
            "GET %s status=%s body=%s", response.request.url, response.status_code, response.text[:500]
        )

        if response.status_code != 200:
            self._log_error_response(response)
            self._raise_error(response)

        try:
            data = response.json()
        except ValueError as exc:
            raise QWeatherAPIError(
                code=str(response.status_code),
                message=f"response was not valid JSON: {response.text[:200]}",
            ) from exc

        code = data.get("code", "")
        if code and code != "200":
            detail = data.get("status", data.get("message", str(data)[:200]))
            raise QWeatherAPIError(code=code, message=detail)

        return data

    @staticmethod
    def _raise_error(response):
        """Raise QWeatherAPIError from an error response.

        Intentionally does NOT retry — per QWeather best practices, blind retries
        after errors look like DDoS attacks and may cause account suspension.
        See: https://dev.qweather.com/docs/resource/error-code/
        """
        # v2 error format: { "error": { "title", "detail", "status" } }
        try:
            body = response.json()
        except ValueError:
            body = None
        if isinstance(body, dict):
            error_obj = body.get("error") or {}
            if isinstance(error_obj, dict):
                title = error_obj.get("title", "")
                detail = error_obj.get("detail", "")
                if title:
                    message = f"{title}: {detail}" if detail else title
                    raise QWeatherAPIError(code=str(response.status_code), message=message)
        raise QWeatherAPIError(
            code=str(response.status_code),
            message=f"HTTP {response.status_code}: {response.text[:200]}",
        )

    @staticmethod
    def _log_error_response(response):
        """Log a warning for auth/rate-limit errors that could cause account issues."""
        status = response.status_code
        if status == 401:
            logger.warning(
                "QWeather authentication failed (401) — check QWEATHER_KEY_ID "
                "and QWEATHER_PROJECT_ID in .env. Persistent 401 errors may "
                "result in account suspension."
            )
        elif status == 403:
            logger.warning(
                "QWeather access denied (403) — verify your account has "
                "sufficient credit and no overdue payments. Persistent 403 "
                "errors may result in account suspension."
            )
        elif status == 429:
            logger.warning(
                "QWeather rate limit exceeded (429) — requests are being "
                "throttled. Back off and reduce request frequency."
            )
