"""One-page diagnostic for a contributed session. No proxy, shell or request history."""

import logging
import os
import re
from pathlib import Path
from urllib.parse import urlencode

from aiohttp import web

ORIGIN = "https://workloads.canfar.net"
LOGIN = "https://www.cadc-ccda.hia-iha.nrc-cnrc.gc.ca/en/login.html"
STATIC = Path(__file__).resolve().parent
CHECKS = {
    "authorization": "Authorization",
    "cookie": "Cookie",
    "assertion": "X-Canfar-Session-Assertion",
}


def flags(request):
    # Check membership only. Do not parse credentials or enumerate headers.
    result = {name: header in request.headers for name, header in CHECKS.items()}
    origins = request.headers.getall("Origin", [])
    result["origin"] = None if not origins else origins == [ORIGIN]
    return result


async def protect(request, response):
    response.headers.update(
        {
            "Cache-Control": "no-store",
            "Referrer-Policy": "no-referrer",
            "X-Content-Type-Options": "nosniff",
            "X-Frame-Options": "DENY",
            "Cross-Origin-Resource-Policy": "same-origin",
            "Content-Security-Policy": (
                "default-src 'none'; style-src 'unsafe-inline'; script-src 'self'; "
                "connect-src 'self' wss://workloads.canfar.net; frame-ancestors 'none'; "
                "base-uri 'none'; form-action 'none'"
            ),
        }
    )


def create_app(session):
    if not re.fullmatch(r"[a-zA-Z0-9_-]{1,64}", session):
        raise ValueError("Expected a Skaha session ID")
    target = f"{ORIGIN}/session/contrib/{session}/"
    login = LOGIN + "?" + urlencode({"target": target})
    html = (STATIC / "index.html").read_text().replace("{{login}}", login)
    script = (STATIC / "diagnostic.js").read_text()

    async def page(request):
        view = html
        for name, present in flags(request).items():
            view = view.replace(
                "{{" + name + "}}", {True: "Yes", False: "No", None: "Absent"}[present]
            )
        return web.Response(text=view, content_type="text/html")

    async def javascript(request):
        return web.Response(text=script, content_type="application/javascript")

    async def socket(request):
        result = flags(request)
        if result["origin"] is not True:
            raise web.HTTPForbidden()
        ws = web.WebSocketResponse(timeout=2, compress=False, max_msg_size=1024)
        if not ws.can_prepare(request).ok:
            raise web.HTTPBadRequest()
        await ws.prepare(request)
        await ws.send_json(result)
        await ws.close()
        return ws

    app = web.Application(client_max_size=1024, handler_args={"auto_decompress": False})
    app.on_response_prepare.append(protect)
    app.router.add_get("/", page)
    app.router.add_get("/diagnostic.js", javascript)
    app.router.add_get("/ws", socket, allow_head=False)
    return app


if __name__ == "__main__":
    # Also suppress framework parse diagnostics that could include request fragments.
    logging.disable(logging.CRITICAL)
    web.run_app(
        create_app(os.environ["skaha_sessionid"]),
        host="0.0.0.0",
        port=5000,
        access_log=None,
        print=None,
    )
