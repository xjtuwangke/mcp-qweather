# AGENTS.md — MCP QWeather Server

## Project Overview

A **Weather MCP (Model Context Protocol) Server** built with **FastMCP** that wraps the **QWeather (和风天气) API** into standardized MCP tools for AI assistants (Claude, etc.).

- **Language**: Python 3.15+ (uv-managed; `.python-version` pins 3.15)
- **Package manager**: uv
- **Framework**: FastMCP (pinned to `>=4.2,<5`)
- **License**: MIT

## Project Structure

```
.
├── apis/
│   ├── __init__.py              # Shared httpx client + exports (GeoAPI, WeatherAPI, MinutelyAPI, AlertAPI)
│   ├── base.py                  # QWeatherAPI base class, JWT auth, validators, error hints
│   ├── geo.py                   # GeoAPI — city_lookup, poi_lookup, poi_range
│   ├── weather.py               # WeatherAPI — weather v1 current/daily/hourly + response normalizers
│   ├── history.py               # HistoryAPI — time machine historical weather (v7)
│   ├── minutely.py              # MinutelyAPI — precipitation, AQI, astronomy, indices
│   ├── alerts.py                # AlertAPI — weatheralert v1 current alerts
│   └── schemas.py               # Empty placeholder for Pydantic models
├── keys/
│   ├── ed25519-public.pem       # Ed25519 public key (committed)
│   └── ed25519-private.pem      # Private key (gitignored)
├── tests/
│   ├── helpers.py               # Shared helpers (result_data)
│   ├── test_units.py            # Offline unit tests — validators/normalizers (no network)
│   ├── test_middleware.py       # Offline tests for ResilientCacheMiddleware (no network)
│   ├── test_integration.py      # Live API integration tests (marked `integration`)
│   ├── test_server_validation.py# Protocol-level error surface (marked `integration`)
│   └── test_health.py           # HTTP mode health endpoint (marked `integration`)
├── server.py                    # MCP server entry point — 18 tools, 2 transport modes
├── middleware.py                # ResilientCacheMiddleware (best-effort response cache)
├── config.py                    # pydantic-settings configuration + fail-fast credential checks
├── test_client.py               # Simple MCP client example
├── pyproject.toml               # uv project config, pytest + ruff settings
├── uv.lock                      # Locked dependency versions
├── .github/workflows/ci.yml     # CI: lint + offline unit tests, optional integration job
├── .dockerignore                # Docker build exclusions
├── Dockerfile                   # Python 3.15-alpine (uv image), HTTP mode
├── docker-compose.yaml          # 127.0.0.1:28001 -> 8000 (loopback only), secret mount, .env
├── docker-run.sh                # Bash deploy script
├── .env.example                 # Environment variable template
└── .gitignore                   # Excludes __pycache__, .venv, .env, private keys
```

## Commands

| Command | Purpose |
|---------|---------|
| `uv sync --extra dev` | Install dependencies incl. test/lint tooling |
| `uv run python server.py --stdio` | Run server in **stdio mode** |
| `uv run python server.py` | Run server in **HTTP mode** (default `127.0.0.1:8000`) |
| `uv run pytest -m "not integration"` | Offline unit tests (no network, no credentials) |
| `uv run pytest -m integration` | Full live-API test suite (consumes quota) |
| `uv run ruff check .` | Lint |
| `./docker-run.sh --detach` | Build & run Docker container |
| `docker compose up -d` | Run via Docker Compose |

## Architecture

### Transport Modes

- **Stdio**: `mcp.run(transport="stdio")` — for local MCP clients (`--stdio` flag)
- **HTTP** (default): `mcp.run(transport="streamable-http", ...)` — for remote access / Docker

Bind address and port come from config: `MCP_HOST` (default `127.0.0.1`) and `MCP_PORT`
(default `8000`). The Docker image sets `MCP_HOST=0.0.0.0`.

### API Client Hierarchy

```
QWeatherAPI (apis/base.py)
├── GeoAPI (apis/geo.py)       — city/POI search, top cities
├── WeatherAPI (apis/weather.py) — weather v1 current/daily/hourly
├── HistoryAPI (apis/history.py) — time machine historical weather
├── MinutelyAPI (apis/minutely.py) — precipitation, AQI, astronomy, indices
└── AlertAPI (apis/alerts.py)  — weatheralert v1
```

### Upstream API Versions (important)

QWeather is retiring old endpoints. **As of 2026-12:**

| Area | Endpoint in use | Deprecation status |
|---|---|---|
| Weather (current/daily/hourly) | `/weather/v1/*` | current; v7 retired 2027-08-01 |
| Grid weather | — (dropped) | v7 retired; superseded by 1 km v1 weather |
| Air quality | `/airquality/v1/*` | current; v7 air retired 2026-06-01 |
| Weather alerts | `/weatheralert/v1/current/{lat}/{lon}` | current; v7 retired 2026-10-01 |
| Geo (city/POI) | `/geo/v2/*` | current |
| Time machine (history) | `/v7/historical/weather` | current (not on the deprecated list); LocationID only, last 10 days excl. today |
| Astronomy | `/v7/astronomy/*` | current (not on the deprecated list) |
| Indices | `/v7/indices/{days}` | current (not on the deprecated list) |
| Minutely precipitation | `/v7/minutely/5m` | current (not on the deprecated list) |

Reference: <https://dev.qweather.com/docs/deprecated/>

### Weather v1 Response Normalization

The v1 weather API returns nested `{"value": 31.71, "unit": "°C"}` objects and
0-1 fractions for humidity/cloud cover. `apis/weather.py` normalizes these into a
flat, unit-labelled shape so tool output stays stable:

- `temperature`, `feelsLike`, `tempMax`, `tempMin` → plain numbers + `temperatureUnit`
- `humidity`, `cloudCover` → 0-1 fractions (documented in the output schema)
- `wind` → `{directionDegree, directionCompass, scale, speed, speedUnit}`
- `unit="i"` is applied client-side (v1 always answers in SI); speed is reported
  in km/h so it stays comparable with the legacy v7 `windSpeed`.
- A **LocationID is resolved to coordinates** via `/geo/v2/city/lookup` first,
  because v1 paths only accept lat/lon.

### JWT Authentication Flow

1. Ed25519 key pair in `keys/` (generated with openssl)
2. Public key uploaded to QWeather console to create JWT credential
3. `QWeatherAPI.generate_jwt()` creates an EdDSA-signed JWT with 15-min expiry
4. The token is cached **process-wide** (class attribute + `asyncio.Lock`) until
   60 s before expiry, then refreshed automatically. All API subclasses share it.

**Note**: PyJWT automatically adds `typ: "JWT"` to the token header. This is compliant with QWeather's current JWT spec but is a reserved field per the [authentication docs](https://dev.qweather.com/docs/configuration/authentication/#json-web-token).

### Key QWeather Documentation

- [Authentication (JWT)](https://dev.qweather.com/docs/configuration/authentication/)
- [Error Codes](https://dev.qweather.com/docs/resource/error-code/) — v1 and v2 formats handled
- [Caching Best Practices](https://dev.qweather.com/docs/best-practices/cache/)
- [No Assumptions](https://dev.qweather.com/docs/best-practices/no-assumptions/) — never assume data completeness
- [Gzip Handling](https://dev.qweather.com/docs/best-practices/gzip/) — enabled on all requests
- [Deprecated endpoints](https://dev.qweather.com/docs/deprecated/)

### Configuration (`config.py`)

Uses `pydantic-settings` with `BaseSettings`. Reads from `.env` file automatically.
Credentials are **not** validated at import time (so offline tests work), but
`require_credentials()` runs before any server or client is constructed and raises
`ConfigurationError` listing every missing value.

| Env Variable | Config Field | Required | Default |
|---|---|---|---|
| `QWEATHER_API_HOST` | `qweather_api_host` | Yes | — |
| `PRIVATE_KEY_PATH` | `private_key_path` | No | `keys/ed25519-private.pem` |
| `QWEATHER_KEY_ID` | `key_id` | Yes | — |
| `QWEATHER_PROJECT_ID` | `project_id` | Yes | — |
| `MCP_HOST` | `host` | No | `127.0.0.1` |
| `MCP_PORT` | `port` | No | `8000` |
| `MCP_CACHE_TTL` | `cache_ttl` | No | `300` (seconds, 0 disables) |
| `MCP_PUBLISHED_HOST` | compose-only | No | `127.0.0.1` |
| `MCP_PUBLISHED_PORT` | compose-only | No | `28001` (host port) |

### Server Composition (`server.py`)

- `FastMCP(..., lifespan=...)` — the lifespan closes the shared httpx client on shutdown
- `ResponseCachingMiddleware` — caches identical tool calls for `MCP_CACHE_TTL` seconds
  (QWeather bills per request and asks clients to cache)
- Server-level `instructions` explain the resolve-then-query workflow to the model

### 18 MCP Tools

**Geo (4)**: `city_lookup`, `poi_lookup`, `poi_range`, `top_city`
**Weather (4)**: `weather_now`, `weather_daily`, `weather_hourly`, `weather_history`
**Alerts (1)**: `alerts_now`
**Minutely/Air/Astro (9)**: `minutely_precipitation`, `indices_forecast`, `air_now`, `air_hourly`, `air_daily`, `air_station`, `astronomy_sun`, `astronomy_moon`, `solar_elevation_angle`

Every tool declares:
- `annotations={"readOnlyHint": True, "destructiveHint": False, "openWorldHint": True}`
- an `output_schema` describing its result
- `Literal`-typed parameters where only a fixed set of values is valid
  (free-form strings are avoided so the JSON Schema carries an `enum`)

> **Note on `output_schema`**: declaring one makes `CallToolResult.data` return a
> structured model instead of a raw dict. Tests use `tests.helpers.result_data()` to
> normalize. Clients that want a plain dict should read `structured_content`.

### Input Validation (`apis/base.py`)

Validators are pure functions. They raise `ValueError` with descriptive messages
**and return the normalized value the caller must use** — this is what makes
coordinate rounding and language normalization actually take effect.

- `validate_coordinates()` / `normalize_coordinates()` — `lon,lat`, rounded to 2 decimals
- `validate_location_id()` — alphanumeric
- `validate_days/hours()` — against allowed tuple sets
- `validate_date()` — yyyyMMdd format and calendar validity
- `validate_time()` — HHmm (24h)
- `validate_timezone()` — ±HHmm with valid hour/minute ranges
- `validate_number/radius/altitude/latitude/longitude()` — range checks (reject `bool`/float)
- `validate_lang()` — normalizes to `"zh"`/`"en"`; **unknown tags raise** instead of silently using English
- `validate_unit()` — `"m"` or `"i"`
- `validate_country_code()` — ISO 3166 alpha-2

### Error Messages

`QWeatherAPIError` carries an agent-actionable `hint` for 401/402/403/429/400/404/204
(e.g. "quota exhausted — tell the user, do not retry"). Network and timeout failures
are converted into the same error type instead of leaking `httpx` exceptions.

## Testing

Two layers:

| Layer | Command | Network | Quota |
|---|---|---|---|
| Unit | `uv run pytest -m "not integration"` | no | none |
| Integration | `uv run pytest -m integration` | yes | consumes |

Integration tests start the real MCP server as a stdio subprocess
(`PythonStdioTransport`) and call tools over the MCP protocol.
Test data: Beijing LocationID `101010100`, coordinates `116.41,39.92`.

When a tool declares `output_schema`, `result.data` is a structured model — use
`tests/helpers.py::result_data()` to get a plain dict.

## Code Conventions

- All tool functions are `async def` and return `dict`
- Parameters use explicit type hints; fixed sets use `Literal`
- `lang` defaults to `None`; tools normalize it with `validate_lang()`
- Tools accept either a LocationID (alphanumeric) or coordinates (`"lon,lat"`)
- Coordinates are normalized with `normalize_coordinates()` before being sent
- Grid weather tools were removed with the v7 retirement; v1 weather is 1 km
- API methods pass params as-is to `_request()` without extra processing
- JWT token generation happens in `generate_jwt()`, called from `_request()` with caching

## Agent Constraints

### Git Commit Policy

1. **Do NOT commit code without human confirmation.** Unless explicitly instructed to commit by the user (e.g. "commit", "提交", "commit and push"), agents must NOT run `git commit`. Always ask for confirmation before committing.

2. **Pre-commit checks are mandatory for code changes.** Before any `git commit` involving code changes, the following must pass:
   - Lint: `uv run ruff check .`
   - Offline tests: `uv run pytest -m "not integration"`
   - Live tests: `uv run pytest -m integration`
   - Docker build: `docker compose build` (or `docker build -t mcp-weather .`)

3. If any check fails, fix the issue and run the checks again before committing.

### Exceptions

The following do NOT require pre-commit checks (they don't involve code changes):
- Documentation-only changes (README.md, AGENTS.md itself)
- Configuration file edits (.gitignore, .dockerignore, .env.example)
- Dockerfile or docker-compose.yaml changes — only Docker build check is required, tests optional

## Dependencies

| Package | Purpose |
|---------|---------|
| `fastmcp` | MCP server framework (pinned `>=4.2,<5`) |
| `httpx` | Async HTTP client for QWeather API (shared instance with connection pool) |
| `cryptography` | Ed25519 private key loading and signing |
| `pydantic-settings` | .env-based configuration |
| `python-dotenv` | .env file loading (required by pydantic-settings for env_file support) |
| `pytest` / `pytest-asyncio` | Test runner (dev extra) |
| `ruff` | Lint (dev extra) |
