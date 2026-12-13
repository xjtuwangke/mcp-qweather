#!/usr/bin/env python3
"""Offline unit tests: validators, normalizers and configuration.

No network, no credentials, no API quota.
Run: uv run pytest -m "not integration"
"""

from __future__ import annotations

import pytest

from apis.base import (
    QWeatherAPIError,
    is_coordinate_location,
    normalize_coordinates,
    validate_altitude,
    validate_coordinates,
    validate_country_code,
    validate_date,
    validate_days,
    validate_hours,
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
from apis.minutely import MinutelyAPI
from apis.weather import _parse_count, _Units

# --- coordinate normalization ------------------------------------------------


def test_coordinates_are_rounded_to_two_decimals():
    assert validate_coordinates("116.41556,39.92687") == (116.42, 39.93)


def test_normalize_coordinates_returns_canonical_string():
    # Regression: the rounded value used to be discarded and the raw string sent
    # to an API that only accepts two decimals.
    assert normalize_coordinates("116.41556,39.92687") == "116.42,39.93"
    assert normalize_coordinates("116.41,39.92") == "116.41,39.92"
    assert normalize_coordinates("-73.98572,40.74843") == "-73.99,40.75"


@pytest.mark.parametrize(
    "value",
    ["116.41,39.92", "-180,-90", "180,90", "0,0", "116.4,39.9"],
)
def test_valid_coordinates_accepted(value):
    assert is_coordinate_location(value) is True


@pytest.mark.parametrize(
    "value",
    ["invalid,coords", "116.41", "Beijing", "181,39.92", "116.41,91", "", "a,b"],
)
def test_invalid_coordinates_rejected(value):
    assert is_coordinate_location(value) is False


@pytest.mark.parametrize("value", ["181,39.92", "116.41,91"])
def test_out_of_range_coordinates_raise(value):
    with pytest.raises(ValueError):
        validate_coordinates(value)


def test_coordinates_reject_non_string():
    with pytest.raises(ValueError):
        validate_coordinates(None)


# --- language ----------------------------------------------------------------


@pytest.mark.parametrize("raw", ["zh", "ZH", "zh-hans", "zh-hant", "zh-CN", "zh-TW"])
def test_chinese_language_aliases(raw):
    assert validate_lang(raw) == "zh"


@pytest.mark.parametrize("raw", ["en", "EN", "en-US", "en-GB"])
def test_english_language_aliases(raw):
    assert validate_lang(raw) == "en"


def test_lang_none_and_empty():
    assert validate_lang(None) is None
    assert validate_lang("") is None


def test_unknown_language_is_rejected_instead_of_silently_using_english():
    # Regression: any unknown tag used to be coerced to "en" with no warning.
    with pytest.raises(ValueError, match="Unsupported language"):
        validate_lang("ja")
    with pytest.raises(ValueError, match="Unsupported language"):
        validate_lang("english")


# --- numeric parameters ------------------------------------------------------


def test_number_bounds():
    assert validate_number(10) == 10
    with pytest.raises(ValueError, match="between 1 and 20"):
        validate_number(100)
    with pytest.raises(ValueError, match="between 1 and 20"):
        validate_number(0)


def test_number_rejects_bool_and_float():
    # bool is an int subclass; True must not silently mean 1.
    with pytest.raises(ValueError, match="must be an integer"):
        validate_number(True)
    with pytest.raises(ValueError, match="must be an integer"):
        validate_number(1.5)


def test_radius_bounds():
    assert validate_radius(5) == 5
    with pytest.raises(ValueError, match="between 1km and 50km"):
        validate_radius(100)


def test_altitude_bounds_and_rounding():
    assert validate_altitude(43.5) == 44
    with pytest.raises(ValueError, match="Altitude"):
        validate_altitude(20000)


def test_latitude_longitude_rounding():
    assert validate_latitude(39.92687) == 39.93
    assert validate_longitude(116.41556) == 116.42
    with pytest.raises(ValueError):
        validate_latitude(100)
    with pytest.raises(ValueError):
        validate_longitude(-181)


# --- tokens ------------------------------------------------------------------


@pytest.mark.parametrize("value", ["3d", "7d", "10d", "15d", "30d"])
def test_valid_days(value):
    assert validate_days(value) == value


def test_invalid_days():
    with pytest.raises(ValueError, match="Invalid days value"):
        validate_days("5d")


@pytest.mark.parametrize("value", ["24h", "72h", "168h"])
def test_valid_hours(value):
    assert validate_hours(value) == value


def test_invalid_hours():
    with pytest.raises(ValueError, match="Invalid hours value"):
        validate_hours("48h")


@pytest.mark.parametrize("value", ["m", "i", "M", "I"])
def test_valid_unit(value):
    assert validate_unit(value) == value.lower()


def test_invalid_unit():
    with pytest.raises(ValueError, match="Invalid unit"):
        validate_unit("x")


def test_unit_none():
    assert validate_unit(None) is None


# --- dates, times, timezones -------------------------------------------------


def test_valid_date():
    assert validate_date("20260201") == "20260201"


@pytest.mark.parametrize("value", ["2026-02-01", "20261301", "2026021", ""])
def test_invalid_date(value):
    with pytest.raises(ValueError, match="Invalid date"):
        validate_date(value)


def test_valid_time():
    assert validate_time("1230") == "1230"


@pytest.mark.parametrize("value", ["2400", "1260", "930", "12:30"])
def test_invalid_time(value):
    with pytest.raises(ValueError, match="Invalid time"):
        validate_time(value)


@pytest.mark.parametrize("value", ["+0800", "-0530", "0800"])
def test_valid_timezone(value):
    assert validate_timezone(value) == value


@pytest.mark.parametrize("value", ["9900", "-0000", "08:00"])
def test_invalid_timezone(value):
    with pytest.raises(ValueError, match="Invalid timezone"):
        validate_timezone(value)


# --- ids ---------------------------------------------------------------------


@pytest.mark.parametrize("value", ["101010100", "P53763", "10101010007A"])
def test_valid_location_id(value):
    assert validate_location_id(value) == value


@pytest.mark.parametrize("value", ["", "abc-def", "北京"])
def test_invalid_location_id(value):
    with pytest.raises(ValueError, match="Invalid LocationID"):
        validate_location_id(value)


def test_country_code_is_lowercased():
    assert validate_country_code("CN") == "cn"
    with pytest.raises(ValueError, match="country code"):
        validate_country_code("xxx")


# --- error hints -------------------------------------------------------------


@pytest.mark.parametrize(
    "code", ["401", "402", "403", "429", "400", "404"]
)
def test_error_messages_carry_an_actionable_hint(code):
    error = QWeatherAPIError(code=code, message="upstream detail")
    assert "upstream detail" in str(error)
    assert " — " in str(error), "expected a hint after the message"


def test_quota_error_tells_the_caller_not_to_retry():
    assert "Do not retry" in QWeatherAPIError(code="402").hint


# --- forecast counts ---------------------------------------------------------


@pytest.mark.parametrize(
    ("raw", "suffix", "limit", "expected"),
    [("7d", "d", 30, 7), ("3d", "d", 30, 3), ("24h", "h", 240, 24), (72, "h", 240, 72)],
)
def test_parse_count(raw, suffix, limit, expected):
    assert _parse_count(raw, suffix, limit, "days") == expected


@pytest.mark.parametrize("raw", ["abc", "0d", "999d", ""])
def test_parse_count_rejects_invalid(raw):
    with pytest.raises(ValueError):
        _parse_count(raw, "d", 30, "days")


# --- unit conversion ---------------------------------------------------------


def test_metric_units_are_passthrough():
    units = _Units(imperial=False)
    assert units.temperature({"value": 20.0, "unit": "°C"}) == 20.0
    assert units.temperature_unit == "°C"


def test_imperial_units_convert():
    units = _Units(imperial=True)
    assert units.temperature({"value": 0.0, "unit": "°C"}) == 32.0
    assert units.temperature({"value": 100.0, "unit": "°C"}) == 212.0
    assert units.speed({"value": 10.0, "unit": "m/s"}) == 36.0
    assert units.temperature_unit == "°F"


def test_unit_conversion_handles_missing_values():
    units = _Units(imperial=True)
    assert units.temperature(None) is None
    assert units.speed({}) is None


# --- indices -----------------------------------------------------------------


@pytest.mark.asyncio
async def test_indices_reject_unknown_type_ids():
    api = MinutelyAPI()
    with pytest.raises(ValueError, match="Invalid index type"):
        await api.indices_forecast("101010100", "99", "1d")


@pytest.mark.asyncio
async def test_indices_reject_bad_days():
    api = MinutelyAPI()
    with pytest.raises(ValueError, match="Invalid days"):
        await api.indices_forecast("101010100", "3", "5d")
