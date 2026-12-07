"""
PayGuard Gemini helper: passes Gemini API traffic (normal requests and the
Live voice WebSocket) from the main server to Google, from a US region.

Why: Google answers "User location is not supported" to requests coming from
the main server's Singapore address. This helper runs in a US region and only
forwards; it stores nothing and never sees payment data.

Settings (environment variables):
  PROXY_TOKEN  - secret shared with the main server (GEMINI_PROXY_TOKEN there).
                 Requests without it are refused, so this is not an open relay.
  PORT         - set by Render.
"""
import asyncio
import hmac
import os
import re

import aiohttp
from aiohttp import web

UPSTREAM = "https://generativelanguage.googleapis.com"
UPSTREAM_WS = "wss://generativelanguage.googleapis.com"
TOKEN_HEADER = "x-proxy-token"

# Headers that belong to one connection and must not be copied across.
_DROP = {
    "host", "connection", "keep-alive", "upgrade", "proxy-connection",
    "transfer-encoding", "te", "trailer", "content-length", "accept-encoding",
    "content-encoding", TOKEN_HEADER,
}


def _clean(headers) -> dict:
    return {
        k: v for k, v in headers.items()
        if k.lower() not in _DROP and not k.lower().startswith("sec-websocket")
    }


def _target_path(request: web.Request) -> str:
    path = re.sub(r"/{2,}", "/", request.path)
    return path + (f"?{request.query_string}" if request.query_string else "")


def _allowed(request: web.Request) -> bool:
    expected = os.environ.get("PROXY_TOKEN", "")
    given = request.headers.get(TOKEN_HEADER, "")
    # No token configured = refuse everything (safer than an open relay).
    return bool(expected) and hmac.compare_digest(given, expected)


async def health(_request: web.Request) -> web.Response:
    return web.Response(text="ok")


async def _relay_ws(request: web.Request) -> web.WebSocketResponse:
    client_ws = web.WebSocketResponse(max_msg_size=0)
    await client_ws.prepare(request)
    session: aiohttp.ClientSession = request.app["session"]
    try:
        async with session.ws_connect(
            UPSTREAM_WS + _target_path(request),
            headers=_clean(request.headers),
            max_msg_size=0,
        ) as google_ws:

            closing = {"code": 1000, "reason": b""}

            async def pump(source, sink, from_google: bool):
                while True:
                    msg = await source.receive()
                    if msg.type == aiohttp.WSMsgType.TEXT:
                        await sink.send_str(msg.data)
                    elif msg.type == aiohttp.WSMsgType.BINARY:
                        await sink.send_bytes(msg.data)
                    else:
                        if from_google and msg.type == aiohttp.WSMsgType.CLOSE:
                            # Keep Google's reason, e.g. a quota or model error.
                            closing["code"] = msg.data or 1000
                            closing["reason"] = (msg.extra or "").encode()[:120]
                        return

            tasks = [
                asyncio.create_task(pump(client_ws, google_ws, False)),
                asyncio.create_task(pump(google_ws, client_ws, True)),
            ]
            await asyncio.wait(tasks, return_when=asyncio.FIRST_COMPLETED)
            for task in tasks:
                task.cancel()
            if not client_ws.closed:
                await client_ws.close(code=closing["code"], message=closing["reason"])
    except aiohttp.WSServerHandshakeError as error:
        await client_ws.close(code=1011, message=f"Google refused: {error.status}".encode()[:120])
    except aiohttp.ClientError as error:
        await client_ws.close(code=1011, message=f"Google unreachable: {type(error).__name__}".encode())
    return client_ws


async def forward(request: web.Request) -> web.StreamResponse:
    if not _allowed(request):
        return web.json_response({"error": "forbidden"}, status=403)
    if request.headers.get("upgrade", "").lower() == "websocket":
        return await _relay_ws(request)

    session: aiohttp.ClientSession = request.app["session"]
    body = await request.read()
    async with session.request(
        request.method,
        UPSTREAM + _target_path(request),
        headers=_clean(request.headers),
        data=body or None,
    ) as google:
        response = web.StreamResponse(status=google.status, headers=_clean(google.headers))
        await response.prepare(request)
        # Stream chunk by chunk so streamed answers arrive as they are made.
        async for chunk in google.content.iter_any():
            await response.write(chunk)
        await response.write_eof()
        return response


async def _start(app: web.Application):
    app["session"] = aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=None, sock_connect=20))


async def _stop(app: web.Application):
    await app["session"].close()


def make_app() -> web.Application:
    app = web.Application(client_max_size=50 * 1024 * 1024)
    app.on_startup.append(_start)
    app.on_cleanup.append(_stop)
    app.router.add_get("/health", health)
    app.router.add_route("*", "/{tail:.*}", forward)
    return app


if __name__ == "__main__":
    web.run_app(make_app(), host="0.0.0.0", port=int(os.environ.get("PORT", "8080")))
