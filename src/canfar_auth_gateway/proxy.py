"""A single private backend for all paths in one contributed session."""

import asyncio
import time

from aiohttp import (
    ClientError,
    ClientSession,
    ClientTimeout,
    DummyCookieJar,
    TCPConnector,
    TraceConfig,
    UnixConnector,
    WSMsgType,
    web,
)
from yarl import URL

from .identity import Denied, Policy, WrongOwner

REQUEST_HEADERS = ("Accept", "Content-Type", "Range", "If-Range", "If-Match", "If-None-Match")
RESPONSE_HEADERS = (
    "Content-Type",
    "Content-Encoding",
    "Content-Disposition",
    "Content-Range",
    "Accept-Ranges",
    "ETag",
    "Last-Modified",
)
CLIENT = web.AppKey("client", ClientSession)


async def protect_response(request, response):
    response.headers.update(
        {
            "Cache-Control": "no-store",
            "X-Content-Type-Options": "nosniff",
            "Referrer-Policy": "no-referrer",
            "X-Frame-Options": "DENY",
            "Cross-Origin-Resource-Policy": "same-origin",
        }
    )


async def block_redirect(*args):
    # ws_connect can follow a redirect internally. Never leave the configured backend.
    raise ClientError("Redirect blocked")


def create_app(policy: Policy, *, socket_path: str | None = None, port: int | None = None):
    if (socket_path is None) == (port is None):
        raise ValueError("Select exactly one private backend")
    if port is not None and (not 1 <= port <= 65535 or port == 5000):
        raise ValueError("Invalid application port")

    async def client_context(app):
        connector = UnixConnector(path=socket_path) if socket_path else TCPConnector()
        trace = TraceConfig()
        trace.on_request_redirect.append(block_redirect)
        async with ClientSession(
            connector=connector,
            cookie_jar=DummyCookieJar(),
            trust_env=False,
            trace_configs=[trace],
            auto_decompress=False,
            timeout=ClientTimeout(total=None, connect=5, sock_read=60),
            skip_auto_headers={"Accept-Encoding"},
        ) as client:
            app[CLIENT] = client
            yield

    async def handle(request):
        try:
            expires = policy.authorize(request.headers)
        except WrongOwner:
            raise web.HTTPForbidden() from None
        except Denied:
            raise web.HTTPUnauthorized() from None

        upgrade = "Upgrade" in request.headers
        if request.method not in {"GET", "HEAD", "POST", "PUT", "PATCH", "DELETE", "OPTIONS"}:
            raise web.HTTPForbidden()
        origins = request.headers.getall("Origin", [])
        if (origins or upgrade or request.method not in {"GET", "HEAD"}) and origins != [
            policy.origin
        ]:
            raise web.HTTPForbidden()
        navigation = (
            request.method == "GET"
            and not upgrade
            and request.headers.get("Sec-Fetch-Mode") == "navigate"
            and request.headers.get("Sec-Fetch-Dest") == "document"
        )
        if not navigation and request.headers.get("Sec-Fetch-Site", "none") not in {
            "none",
            "same-origin",
        }:
            raise web.HTTPForbidden()
        if (
            not request.raw_path.startswith("/")
            or request.path.startswith("//")
            or "\\" in request.path
        ):
            raise web.HTTPBadRequest()
        # Use only the path and query from the incoming URL. Never use the incoming Host.
        url = URL.build(
            scheme="http",
            host="127.0.0.1",
            port=port,
            path=request.rel_url.raw_path,
            query_string=request.rel_url.raw_query_string,
            encoded=True,
        )

        deadline = asyncio.timeout(max(0, expires - time.time()))
        try:
            async with deadline:
                if upgrade:
                    return await websocket(request, url, deadline)
                return await http(request, url)
        except TimeoutError:
            raise web.HTTPGatewayTimeout() from None
        except (ClientError, OSError):
            raise web.HTTPBadGateway() from None

    app = web.Application(client_max_size=8 * 1024 * 1024)
    app.cleanup_ctx.append(client_context)
    app.on_response_prepare.append(protect_response)
    app.router.add_route("*", "/{path:.*}", handle)
    return app


async def http(request, url):
    if "Content-Encoding" in request.headers:
        raise web.HTTPUnsupportedMediaType()
    headers = {k: request.headers[k] for k in REQUEST_HEADERS if k in request.headers}
    body = await request.read() if request.can_read_body else None
    async with request.app[CLIENT].request(
        request.method, url, headers=headers, data=body, allow_redirects=False
    ) as upstream:
        if upstream.status < 200 or (300 <= upstream.status < 400 and upstream.status != 304):
            raise web.HTTPBadGateway()
        headers = {k: upstream.headers[k] for k in RESPONSE_HEADERS if k in upstream.headers}
        response = web.StreamResponse(status=upstream.status, headers=headers)
        await response.prepare(request)
        try:
            async for chunk in upstream.content.iter_chunked(65536):
                await response.write(chunk)
            await response.write_eof()
        except (asyncio.CancelledError, ClientError, OSError):
            # Headers have already gone out. Do not append an error page to the stream.
            if request.transport:
                request.transport.close()
            raise
        return response


async def relay(source, destination):
    async for message in source:
        if message.type == WSMsgType.BINARY:
            await destination.send_bytes(message.data)
        elif message.type == WSMsgType.TEXT:
            await destination.send_str(message.data)
        else:
            break


async def websocket(request, url, deadline):
    protocols = [
        p.strip() for p in request.headers.get("Sec-WebSocket-Protocol", "").split(",") if p.strip()
    ]
    if (
        request.method != "GET"
        or not web.WebSocketResponse(protocols=protocols).can_prepare(request).ok
    ):
        raise web.HTTPBadRequest()
    async with request.app[CLIENT].ws_connect(url, protocols=protocols) as upstream:
        if protocols and not upstream.protocol:
            raise web.HTTPBadGateway()
        selected = [upstream.protocol] if upstream.protocol else []
        browser = web.WebSocketResponse(protocols=selected, compress=False, timeout=2)
        await browser.prepare(request)
        tasks = [
            asyncio.create_task(relay(browser, upstream)),
            asyncio.create_task(relay(upstream, browser)),
        ]
        code = 1000
        try:
            done, _ = await asyncio.wait(tasks, return_when=asyncio.FIRST_COMPLETED)
            if any(t.exception() for t in done):
                code = 1011
        except asyncio.CancelledError:
            if not deadline.expired():
                raise
            # The HTTP upgrade is complete. Send a policy close instead of an HTTP error.
            code = 1008
        finally:
            for task in tasks:
                task.cancel()
            await asyncio.gather(*tasks, return_exceptions=True)
            await browser.close(code=code)
        return browser
