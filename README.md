# tg-bot-server (TGFile)

基于 **FastAPI + Telethon + telegram-bot-api** 的 Telegram Bot 服务端，提供 Bot API 透明代理 + Telethon 流式文件下载能力，专为 Hugging Face Docker Spaces 部署设计。

## 架构

```
Docker 容器 (supervisord)
│
├── FastAPI (uvicorn :7860)          ← 对外入口
│   ├── GET /                        健康检查
│   ├── GET /test/*                  网络/API 诊断端点
│   ├── GET|POST /bot<token>/*       透明代理 → telegram-bot-api :8081
│   ├── GET /file/bot<token>/telethon/*   Telethon 流式文件下载
│   └── POST /bot<token>/getFile     telethon: file_id 拦截
│
└── telegram-bot-api (:8081)         本地 Bot API 服务
```

## 功能

| 功能 | 说明 |
|------|------|
| **Bot API 透明代理** | 将 `/bot<token>/...` 请求转发到本地 `telegram-bot-api` 服务 |
| **Telethon 流式文件** | 通过 Telethon 客户端从 Telegram 频道/群组流式下载文件，支持中文文件名（RFC 5987 编码） |
| **getFile 拦截** | 自动拦截 `telethon:` 前缀的 file_id 请求，返回重定向路径 |
| **诊断端点** | DNS 解析、TCP 连通性、Bot API 测试、MTProto 直连测试、Bot 客户端测试 |
| **Hugging Face Spaces 就绪** | Dockerfile 配置 `PORT=7860`，supervisord 管理多进程 |

## 快速开始

### 环境变量

| 变量 | 必需 | 说明 |
|------|------|------|
| `TELEGRAM_API_ID` | ✅ | Telegram API ID（从 [my.telegram.org](https://my.telegram.org) 获取） |
| `TELEGRAM_API_HASH` | ✅ | Telegram API Hash |
| `TELEGRAM_BOT_TOKEN` | ✅ | Bot Token（从 [@BotFather](https://t.me/BotFather) 获取） |
| `BOT_API_BACKEND` | ❌ | Bot API 后端地址，默认 `http://localhost:8081` |

### 本地运行

```bash
# 1. 安装依赖
pip install -r requirements.txt

# 2. 设置环境变量
export TELEGRAM_API_ID=123456
export TELEGRAM_API_HASH=your_hash
export TELEGRAM_BOT_TOKEN=123456:abc

# 3. 启动（直接运行 FastAPI 调试）
uvicorn main:app --host 0.0.0.0 --port 7860 --reload
```

> 生产环境建议使用 Docker + supervisord（同时运行 telegram-bot-api）。

### Docker 部署

```bash
# 构建
docker build -t tg-bot-server .

# 运行
docker run -d \
  -p 7860:7860 \
  -e TELEGRAM_API_ID=123456 \
  -e TELEGRAM_API_HASH=your_hash \
  -e TELEGRAM_BOT_TOKEN=123456:abc \
  --name tg-bot-server \
  tg-bot-server
```

### Hugging Face Spaces 部署

1. 创建 Docker Space：`https://huggingface.co/new-space?sd-docker`
2. 将本目录推送至 Space 仓库
3. 在 Space Settings 中配置环境变量（`TELEGRAM_API_ID`、`TELEGRAM_API_HASH`、`TELEGRAM_BOT_TOKEN`）
4. Space 自动构建并监听 `:7860`

## API 端点

### 健康检查

```http
GET /
```
```json
{
  "status": "ok",
  "api_id_configured": true,
  "api_hash_configured": true,
  "bot_token_configured": true
}
```

### 诊断端点

| 路径 | 说明 |
|------|------|
| `GET /test/dns` | DNS 解析测试（api.telegram.org + 5 个 DC IP） |
| `GET /test/tcp` | TCP 连接测试（HTTPS 443 + MTProto 80/443） |
| `GET /test/bot?token=...` | Bot API 连通性测试 |
| `GET /test/mtproto` | MTProto 直连测试（5 个 DC） |
| `GET /test/bot-connect` | Bot 客户端连接测试（getMe） |

### Bot API 代理

所有 `/{path:path}` 请求自动处理：

- **Telethon 文件请求** — `/file/bot<token>/telethon/<channel>/<msg_id>/<name>` 直接流式下载
- **getFile 请求** — `file_id=telethon:channel:msg_id:name` 格式自动拦截
- **其他请求** — 透明转发到 `BOT_API_BACKEND`（默认 `localhost:8081`）

### Telethon 文件 ID 格式

```
telethon:<channel_username>|<channel_id>:<message_id>:<file_name>
```

示例：
```
telethon:-1001234567890:42:doc.pdf
telethon:mychannel:100:photo.jpg
```

## 项目结构

```
tg-bot-server/
├── main.py              # FastAPI 应用主体（329 行）
├── requirements.txt     # Python 依赖
├── Dockerfile           # Docker 构建文件
├── supervisord.conf     # 进程管理配置
└── README.md            # 本文件
```

## 技术细节

### 文件名编码（RFC 5987）

Telethon 流式下载返回的 `Content-Disposition` header 使用 RFC 5987 标准编码中文字符：

```python
disp = f'attachment; filename="{safe_name}"; filename*=UTF-8\'\'{quote(file_name)}'
```

确保浏览器正确解析含中文的文件名。

### supervisord 双进程

- **tg-bot-server** — `uvicorn main:app --host 0.0.0.0 --port 7860`，FastAPI Web 服务（代理 + 流式下载），自动重启
- **telegram-bot-api** — 第三方编译的 `telegram-bot-api` 二进制（来自 [jakbin/telegram-bot-api-binary](https://github.com/jakbin/telegram-bot-api-binary)），监听 `:8081`，自动重启

### MTProto DC IP

硬编码了 5 个 Telegram Data Center 的 IP 地址用于连通性测试：

| DC | IP |
|----|----|
| DC1 | 149.154.175.11 |
| DC2 | 149.154.175.12 |
| DC3 | 149.154.175.13 |
| DC4 | 149.154.175.14 |
| DC5 | 149.154.175.15 |

## 依赖

| 包 | 用途 |
|----|------|
| `fastapi` | Web 框架 |
| `uvicorn` | ASGI 服务器 |
| `httpx` | 异步 HTTP 客户端（反向代理） |
| `telethon` | Telegram MTProto 客户端（流式文件下载） |
