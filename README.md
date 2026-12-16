# Weather MCP Server

基于 [FastMCP](https://gofastmcp.com) 框架开发的天气预报 MCP 服务，集成和风天气 API。

## 特性

- **18 个工具** — 天气、地理、空气质量、天文、**灾害预警**、历史天气等数据查询
- **最新 API 版本** — 天气使用 v1、空气质量使用 v1、预警使用 weatheralert v1（旧 v7 接口已陆续停服）
- **面向 Agent 设计** — 参数带枚举、工具带 output schema 与只读注解、错误信息可直接指导下一步动作
- **JWT 认证** — Ed25519 签名保障安全，令牌进程内共享
- **内置缓存** — 相同调用按 TTL 缓存，节省配额（和风天气官方建议）
- **Docker 部署** — 支持 IP:Port 远程访问（HTTP 模式）

## 快速开始

### 1. 配置环境变量

```bash
cp .env.example .env
# 编辑 .env 填入凭据
```

### 2. 本地运行

```bash
uv sync --extra dev
uv run python server.py --stdio   # Stdio 模式（本地 MCP 客户端）
uv run python server.py           # HTTP 模式（默认 127.0.0.1:8000）
```

### 3. Docker 部署 (HTTP 模式)

```bash
# 配置环境变量
export QWEATHER_API_HOST="https://xxx.qweatherapi.com"
export QWEATHER_KEY_ID="your-key-id"
export QWEATHER_PROJECT_ID="your-project-id"

# 运行容器
./docker-run.sh --detach
```

或使用 docker-compose:

```bash
cp .env.example .env
# 编辑 .env 填入凭据
docker compose up -d
```

---

## 工具列表

### Geo Tools (地理查询)

| 工具 | 功能 |
|------|------|
| `city_lookup` | 城市搜索 (名称/坐标/LocationID)，返回 LocationID 供其他工具使用 |
| `poi_lookup` | POI 搜索 (景点 `scenic` / 潮汐站 `TSTA`) |
| `poi_range` | 周边 POI 搜索 (指定半径) |
| `top_city` | 热门城市列表 (全球或指定国家) |

### Weather Tools (天气预报，weather v1)

| 工具 | 功能 |
|------|------|
| `weather_now` | 实时天气 |
| `weather_daily` | 每日预报 (3d/7d/10d/15d/30d，最多 30 天) |
| `weather_hourly` | 逐小时预报 (24h/72h/168h) |
| `weather_history` | 时光机：最近 10 天内某一天的历史天气 (仅 LocationID) |

> v1 为 1 公里分辨率，参数为经纬度；传入 LocationID 时会先自动解析为坐标。
> `weather_daily` 的 `date` 默认是地点当地日历日（请求带 `localTime=true`）；所有天气工具都支持 `local_time` 参数。

### Alerts Tools (灾害预警)

| 工具 | 功能 |
|------|------|
| `alerts_now` | 指定坐标当前生效的官方天气预警（台风/暴雨/大风等） |

### Minutely/Air/Astronomy Tools

| 工具 | 功能 |
|------|------|
| `minutely_precipitation` | 分钟级降水 (未来 2 小时, 仅中国) |
| `indices_forecast` | 生活指数 (穿衣/洗车/紫外线等 16 项) |
| `air_now` | 实时空气质量 (按坐标) |
| `air_hourly` | 24 小时空气质量预报 |
| `air_daily` | 3 天空气质量预报 |
| `air_station` | 监测站空气质量数据 |
| `astronomy_sun` | 日出日落 |
| `astronomy_moon` | 月相月升月落 |
| `solar_elevation_angle` | 太阳高度角/方位角 |

### indices_forecast 指数类型（`type=0` 表示全部）

| ID | 类型 | ID | 类型 |
|----|------|----|------|
| 1 | 运动指数 | 9 | 感冒指数 |
| 2 | 洗车指数 | 10 | 空气污染扩散指数 |
| 3 | 穿衣指数 | 11 | 空调开启指数 |
| 4 | 钓鱼指数 | 12 | 太阳镜指数 |
| 5 | 紫外线指数 | 13 | 化妆指数 |
| 6 | 旅游指数 | 14 | 晾晒指数 |
| 7 | 过敏指数 | 15 | 交通指数 |
| 8 | 舒适度指数 | 16 | 防晒指数 |

### 关于返回值

每个工具都声明了 `output_schema`，因此 MCP 客户端拿到的 `CallToolResult`：

- `structured_content` — 结构化 dict（推荐读取）
- `data` — 解析后的结构化模型（声明了 output schema 时不再是裸 dict）
- `content[0].text` — JSON 字符串

主要字段说明：

- `humidity` / `cloudCover` 为 **0-1 小数**，不是百分比
- `unit="i"` 时温度用 `°F`、风速用 `km/h`、气压用 `inHg`、能见度用 `mi`
- 预警的 `severity` 取值：`extreme` / `severe` / `moderate` / `minor` / `unknown`

---

## MCP客户端连接

### 方式1: Stdio本地进程

适用于同一主机上的客户端:

```python
import asyncio
from fastmcp import Client
from fastmcp.client.transports import PythonStdioTransport

async def main():
    transport = PythonStdioTransport("server.py", args=["--stdio"], cwd="/path/to/mcp-weather")
    async with Client(transport) as client:
        result = await client.call_tool("weather_now", {"location": "101010100"})
        print(result.structured_content)

        result = await client.call_tool("city_lookup", {"location": "Beijing", "number": 3})
        print(result.structured_content)

asyncio.run(main())
```

### 方式2: HTTP远程访问

容器默认使用HTTP模式运行，客户端连接:

```python
import asyncio
from fastmcp import Client

async def main():
    client = Client("http://localhost:8000/mcp")
    async with client as c:
        tools = await c.list_tools()
        result = await c.call_tool("weather_now", {"location": "101010100"})
        print(result.structured_content)

asyncio.run(main())
```

> **注意**: 如果使用 `docker-compose.yaml` 部署，主机端口为 **28001**，连接地址应为 `http://127.0.0.1:28001/mcp`（仅回环，外部需 SSH 隧道）。

---

## Docker部署详解

### 文件说明

| 文件 | 说明 |
|------|------|
| `Dockerfile` | 容器镜像构建 (直接运行 venv 内解释器，不在启动时联网重建) |
| `docker-compose.yaml` | Compose编排 (仅监听 127.0.0.1:28001) |
| `docker-run.sh` | 快速启动脚本 (主机端口8000) |
| `.dockerignore` | 镜像构建排除 |

### 密钥注入方式

镜像**不含** `keys/*.pem`，必须挂载并设置 `PRIVATE_KEY_PATH`。

#### 方式1: 文件挂载 (推荐)

```bash
docker run -d \
  -p 8000:8000 \
  -v $(pwd)/keys/ed25519-private.pem:/run/secrets/private_key.pem:ro \
  -e PRIVATE_KEY_PATH=/run/secrets/private_key.pem \
  -e QWEATHER_API_HOST=https://xxx.qweatherapi.com \
  -e QWEATHER_KEY_ID=your-key-id \
  -e QWEATHER_PROJECT_ID=your-project-id \
  mcp-weather:latest
```

#### 方式2: docker-compose

```bash
cp .env.example .env
# 编辑 .env 填入凭据
docker compose up -d
```

### 验证部署

```bash
# 检查容器状态
docker ps | grep mcp-weather

# 查看日志
docker logs -f mcp-weather

# 健康检查
curl http://localhost:8000/.well-known/health

# 测试连接 (主机端口8000, docker-compose则用28001)
uv run python -c "
import asyncio
from fastmcp import Client
async def test():
    async with Client('http://localhost:8000/mcp') as c:
        tools = await c.list_tools()
        print(f'Tools: {len(tools)}')
asyncio.run(test())
"
```

---

## 认证方式

使用JWT (Ed25519) 进行身份认证:

1. **生成Ed25519密钥对** (已生成):
   ```bash
   openssl genpkey -algorithm ED25519 -out keys/ed25519-private.pem
   openssl pkey -pubout -in keys/ed25519-private.pem > keys/ed25519-public.pem
   ```

2. **上传公钥** 到[和风天气控制台](https://console.qweather.com/project)创建JWT凭据

3. **配置环境变量**:
   ```
   QWEATHER_API_HOST=https://你的APIHost.qweatherapi.com
   QWEATHER_KEY_ID=你的凭据ID
   QWEATHER_PROJECT_ID=你的项目ID
   PRIVATE_KEY_PATH=./keys/ed25519-private.pem
   ```

---

## 项目结构

```
mcp-weather/
├── apis/
│   ├── __init__.py       # 共享 HTTP 客户端 + 包导出
│   ├── base.py           # QWeatherAPI基类, JWT认证, 输入验证器, 错误提示
│   ├── geo.py            # GeoAPI (城市/POI搜索)
│   ├── weather.py        # WeatherAPI (weather v1)
│   ├── minutely.py       # 分钟级降水/空气质量/天文API
│   ├── alerts.py         # AlertAPI (weatheralert v1)
│   └── schemas.py        # Pydantic模型预留
├── keys/
│   ├── ed25519-private.pem   # 私钥 (gitignored)
│   └── ed25519-public.pem    # 公钥
├── tests/
│   ├── test_units.py     # 离线单元测试 (无网络)
│   ├── test_integration.py   # 真实 API 集成测试
│   ├── test_server_validation.py  # 协议层错误校验
│   └── test_health.py    # HTTP 健康检查
├── .github/workflows/ci.yml  # CI (lint + 离线测试)
├── server.py             # MCP服务器入口 (18个工具)
├── middleware.py         # ResilientCacheMiddleware (失败不重跑工具)
├── config.py             # pydantic-settings配置管理
├── test_client.py        # 简单MCP客户端示例
├── pyproject.toml        # uv项目配置
├── uv.lock               # 依赖锁文件
├── Dockerfile            # Docker镜像 (HTTP模式)
├── docker-compose.yaml   # Compose编排 (仅监听 127.0.0.1:28001)
├── docker-run.sh         # 快速启动脚本 (主机端口8000)
├── .dockerignore         # 镜像构建排除
├── .env.example          # 环境变量模板
├── .gitignore            # Git忽略规则
├── LICENSE               # MIT开源许可证
├── AGENTS.md             # Agent开发指南
└── README.md             # 项目文档
```

---

## 测试

```bash
uv run pytest -m "not integration"   # 离线单元测试（无需凭据、不消耗配额）
uv run pytest -m integration         # 真实 API 集成测试（消耗配额）
uv run ruff check .                  # 代码检查
```

---

## 从旧版本升级

| 变化 | 影响 |
|------|------|
| 天气工具从 v7 迁移到 v1 | 返回值结构变化：`temp` → `temperature`，湿度为 0-1 小数；v7 已于 2027-08-01 停服 |
| `grid_weather_*` 三个工具已移除 | v1 天气本身即 1 公里分辨率，直接使用 `weather_*` |
| 新增 `alerts_now` | 预警 v7 已于 2026-10-01 停服，改用 weatheralert v1 |
| 新增 `weather_history` (时光机) | `/v7/historical/weather`，仅接受 LocationID、最近 10 天（不含当天） |
| 新增 `top_city` | `/geo/v2/city/top` 热门城市 |
| `weather_daily` 支持 30 天 | 原先客户端截断在 10 天，现已对齐上游 |
| `weather_daily` 的 `date` 为当地日历日 | 请求默认 `localTime=true`；传 `local_time=false` 可拿 UTC |
| `MCP_CACHE_TTL=0` 现在真正关闭缓存 | 之前 ttl=0 仍会命中缓存 |
| `lang` 传入未知值会报错 | 以前会静默回退为英文 |
| 坐标统一取整到 2 位小数 | 与和风天气要求一致 |
| HTTP 默认监听 `127.0.0.1` | 需要对外暴露时设置 `MCP_HOST=0.0.0.0` |

---

## 下游API文档

- [天气 v1](https://dev.qweather.com/docs/api/weather/)
- [天气预警](https://dev.qweather.com/docs/api/warning/)
- [GeoAPI](https://dev.qweather.com/docs/api/geoapi/)
- [分钟预报](https://dev.qweather.com/docs/api/minutely/)
- [空气质量 API](https://dev.qweather.com/docs/api/air-quality/)
- [天文 API](https://dev.qweather.com/docs/api/astronomy/)
- [认证文档 (JWT)](https://dev.qweather.com/docs/configuration/authentication/)
- [错误码](https://dev.qweather.com/docs/resource/error-code/)
- [已弃用接口清单](https://dev.qweather.com/docs/deprecated/)
- [最佳实践 - 缓存](https://dev.qweather.com/docs/best-practices/cache/)
- [最佳实践 - 不要假设](https://dev.qweather.com/docs/best-practices/no-assumptions/)
