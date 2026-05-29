import os
import asyncio
import json
import time
import mimetypes
import re

from urllib.parse import quote

from fastapi import FastAPI, Query, Request, Response, HTTPException
from fastapi.responses import StreamingResponse
import httpx
from telethon import TelegramClient
from telethon.errors import RPCError
from telethon.network import ConnectionTcpFull
from telethon.sessions import StringSession

app = FastAPI(title="TGFile")

API_ID = os.environ.get("TELEGRAM_API_ID", "")
API_HASH = os.environ.get("TELEGRAM_API_HASH", "")
BOT_TOKEN = os.environ.get("TELEGRAM_BOT_TOKEN", "")

# Telegram MTProto DCs
DC_IPS = {
    1: "149.154.175.11",
    2: "149.154.175.12",
    3: "149.154.175.13",
    4: "149.154.175.14",
    5: "149.154.175.15",
}

TG_API_DOMAIN = "api.telegram.org"

# ─────────────────────────────────────────────
# Telethon Bot 客户端 (流式下载用)
# ─────────────────────────────────────────────

_bot_client_lock = asyncio.Lock()
_bot_client = None


async def get_bot_client():
    global _bot_client
    if _bot_client is not None and _bot_client.is_connected():
        return _bot_client
    async with _bot_client_lock:
        if _bot_client is not None and _bot_client.is_connected():
            return _bot_client
        if not API_ID or not API_HASH or not BOT_TOKEN:
            raise HTTPException(503, "Telegram bot not configured")
        client = TelegramClient(StringSession(), int(API_ID), API_HASH)
        await client.start(bot_token=BOT_TOKEN)
        _bot_client = client
        return client


TELETHON_PREFIX = "telethon:"
TELETHON_FILE_PREFIX = "/file/bot"  # /file/bot<token>/telethon/<channel>/<msg_id>/<name>


@app.get("/")
async def root():
    return {
        "status": "ok",
        "api_id_configured": bool(API_ID),
        "api_hash_configured": bool(API_HASH),
        "bot_token_configured": bool(BOT_TOKEN),
    }


@app.get("/test/dns")
async def test_dns():
    import socket
    results = {}
    try:
        addrs = socket.getaddrinfo(TG_API_DOMAIN, 443)
        results[TG_API_DOMAIN] = list(set(a[4][0] for a in addrs))
    except Exception as e:
        results[TG_API_DOMAIN] = f"FAILED: {e}"
    for dc_id, ip in DC_IPS.items():
        try:
            addrs = socket.getaddrinfo(ip, 443)
            results[f"DC{dc_id} ({ip})"] = list(set(a[4][0] for a in addrs))
        except Exception as e:
            results[f"DC{dc_id} ({ip})"] = f"FAILED: {e}"
    return results


@app.get("/test/tcp")
async def test_tcp():
    import socket
    results = {}
    targets = [(TG_API_DOMAIN, 443, f"{TG_API_DOMAIN}:443")]
    for dc_id, ip in DC_IPS.items():
        targets.append((ip, 443, f"DC{dc_id} MTProto"))
        targets.append((ip, 80, f"DC{dc_id} MTProto (80)"))
    for host, port, label in targets:
        try:
            sock = socket.create_connection((host, port), timeout=5)
            sock.close()
            results[label] = "TCP CONNECT OK"
        except Exception as e:
            results[label] = f"FAILED: {e}"
    return results


@app.get("/test/bot")
async def test_bot(token: str = Query("")):
    if not token:
        return {"error": "need ?token=..."}
    async with httpx.AsyncClient(timeout=15) as client:
        try:
            resp = await client.get(f"https://{TG_API_DOMAIN}/bot{token}/getMe")
            return {
                "status_code": resp.status_code,
                "elapsed_seconds": resp.elapsed.total_seconds(),
                "headers": dict(resp.headers),
                "body": resp.text[:500],
                "note": status_note(resp.status_code),
            }
        except httpx.ConnectError as e:
            return {"error": f"ConnectError: {e}"}
        except httpx.TimeoutException as e:
            return {"error": f"Timeout: {e}"}
        except Exception as e:
            return {"error": f"Exception: {e}"}


@app.get("/test/mtproto")
async def test_mtproto():
    if not API_ID or not API_HASH:
        return {"error": "TELEGRAM_API_ID / TELEGRAM_API_HASH not configured"}
    results = {}
    for dc_id in sorted(DC_IPS.keys()):
        ip = DC_IPS[dc_id]
        port = 443
        label = f"DC{dc_id} ({ip}:{port})"
        try:
            client = TelegramClient(
                StringSession(), int(API_ID), API_HASH,
                connection=ConnectionTcpFull,
            )
            try:
                t0 = time.time()
                await client.connect()
                elapsed = time.time() - t0
                status = "CONNECTED (authorized)" if await client.is_user_authorized() else "CONNECTED (not authorized)"
                results[label] = {"status": status, "elapsed_seconds": round(elapsed, 2)}
            except RPCError as e:
                results[label] = {"status": "RPC_ERROR", "error": str(e)}
            except ConnectionError as e:
                results[label] = {"status": "CONNECTION_ERROR", "error": str(e)}
            except asyncio.TimeoutError:
                results[label] = {"status": "TIMEOUT", "error": "timeout 10s"}
            except OSError as e:
                results[label] = {"status": "OS_ERROR", "error": str(e)}
            finally:
                await client.disconnect()
        except Exception as e:
            results[label] = {"status": "FAILED", "error": str(e)}
    return results


@app.get("/test/bot-connect")
async def test_bot_connect():
    try:
        client = await get_bot_client()
        me = await client.get_me()
        return {
            "status": "ok",
            "id": me.id,
            "username": me.username,
            "first_name": me.first_name,
        }
    except HTTPException as e:
        return {"status": "error", "detail": e.detail}
    except Exception as e:
        return {"status": "error", "detail": str(e)}


def status_note(status: int) -> str:
    if status == 200:
        return "HTTPS OK"
    if status == 401:
        return "HTTPS OK, bad token"
    return f"HTTP {status}"


# ─────────────────────────────────────────────
# Bot API 透明代理 → localhost:8081 (telegram-bot-api)
# ─────────────────────────────────────────────

BOT_API_BACKEND = os.environ.get("BOT_API_BACKEND", "http://localhost:8081")

TELEGRAM_FILE_PREFIX = "telethon/"
TELEGRAM_FILE_RE = re.compile(r"^file/bot[^/]+/telethon/([^/]+)/(\d+)/(.+)$")


def parse_telethon_file_id(file_id: str):
    if not file_id.startswith(TELETHON_PREFIX):
        return None
    parts = file_id[len(TELETHON_PREFIX):].split(":", 3)
    if len(parts) < 2:
        return None
    channel = parts[0]
    msg_id_str = parts[1]
    name = parts[2] if len(parts) > 2 else "file"
    if not msg_id_str.isdigit():
        return None
    return {"channel": channel, "msg_id": int(msg_id_str), "name": name}


async def handle_telethon_file(channel: str, msg_id: int, name: str):
    try:
        client = await get_bot_client()
        entity = await client.get_entity(channel)
        msg = await client.get_messages(entity, ids=msg_id)
        if not msg or not msg.media:
            return Response("File not found", status_code=404)
    except ValueError as e:
        return Response(f"Channel or message not found: {e}", status_code=404)
    except Exception as e:
        return Response(f"Telethon error: {e}", status_code=502)

    file_name = name
    mime_type = None
    file_size = 0
    if hasattr(msg.media, 'document'):
        doc = msg.media.document
        file_size = doc.size
        mime_type = doc.mime_type
        for attr in doc.attributes:
            if hasattr(attr, 'file_name') and attr.file_name:
                file_name = attr.file_name
    elif hasattr(msg.media, 'photo'):
        mime_type = "image/jpeg"

    if not mime_type:
        guessed, _ = mimetypes.guess_type(file_name)
        mime_type = guessed
    content_type = mime_type or "application/octet-stream"

    async def stream_file():
        try:
            async for chunk in client.iter_download(msg.media):
                yield chunk
        except Exception as e:
            print(f"Stream error: {e}")

    # RFC 5987 encoding for non-ASCII filenames (e.g., Chinese)
    safe_name = file_name.encode("ascii", "ignore").decode("ascii") or "file"
    disp = f'attachment; filename="{safe_name}"; filename*=UTF-8\'\'{quote(file_name)}'
    headers = {
        "Content-Disposition": disp,
        "Accept-Ranges": "bytes",
    }
    if file_size:
        headers["Content-Length"] = str(file_size)

    return StreamingResponse(stream_file(), headers=headers, media_type=content_type)


@app.api_route("/{path:path}", methods=["GET", "POST", "DELETE", "PATCH", "PUT"])
async def proxy(path: str, request: Request):
    # ── Telethon file serving: /file/bot<token>/telethon/<channel>/<msg_id>/<name> ──
    m = TELEGRAM_FILE_RE.match(path)
    if m:
        return await handle_telethon_file(m.group(1), int(m.group(2)), m.group(3))

    if not path.startswith(("bot", "file/bot")):
        return Response("Not Found", status_code=404)

    qs = request.url.query

    # ── Telethon getFile: intercept telethon: file_ids ──
    if path.endswith("/getFile") and qs:
        from urllib.parse import parse_qs
        params = parse_qs(qs)
        file_ids = params.get("file_id", [])
        if file_ids:
            ref = parse_telethon_file_id(file_ids[0])
            if ref:
                file_path = f"telethon/{ref['channel']}/{ref['msg_id']}/{ref['name']}"
                return Response(
                    content=json.dumps({
                        "ok": True,
                        "result": {"file_id": file_ids[0], "file_path": file_path},
                    }),
                    media_type="application/json",
                )

    # ── Default: proxy to telegram-bot-api ──
    forward_url = f"{BOT_API_BACKEND}/{path}"
    if qs:
        forward_url += f"?{qs}"
    body = await request.body()
    headers = {k: v for k, v in request.headers.items()
               if k.lower() not in ("host", "content-length",
                                    "x-forwarded-for", "x-forwarded-proto",
                                    "x-forwarded-host", "x-real-ip")}

    async with httpx.AsyncClient(timeout=120) as client:
        try:
            resp = await client.request(
                method=request.method,
                url=forward_url,
                content=body,
                headers=headers,
            )
            return Response(
                content=resp.content,
                status_code=resp.status_code,
                headers={k: v for k, v in resp.headers.items()
                         if k.lower() not in ("transfer-encoding",)},
            )
        except httpx.ConnectError as e:
            return Response(
                content=f'{{"ok":false,"error":"Bot API proxy error: {e}"}}',
                status_code=502,
                media_type="application/json",
            )
        except httpx.TimeoutException as e:
            return Response(
                content=f'{{"ok":false,"error":"Bot API proxy timeout: {e}"}}',
                status_code=504,
                media_type="application/json",
            )
