"""One-page diagnostic for a contributed session. No proxy, shell or request history."""

import logging
import os
import re
from pathlib import Path
from urllib.parse import urlencode

from aiohttp import web
from cryptography.exceptions import UnsupportedAlgorithm

from canfar_auth_gateway.identity import ASSERTION, Denied, Policy, WrongOwner

ORIGIN = "https://workloads.canfar.net"
LOGIN = "https://www.cadc-ccda.hia-iha.nrc-cnrc.gc.ca/en/login.html"
STATIC = Path(__file__).resolve().parent
CHECKS = {
    "authorization": "Authorization",
    "cookie": "Cookie",
    "assertion": ASSERTION,
}


def verification(env):
    """Report configuration problems without revealing values or relaxing checks."""
    if not env.get("skaha_username", "").strip():
        return None, "Skaha owner missing. Identity verification is unavailable."
    if not env.get("GATEWAY_PUBLIC_KEY") and not env.get("GATEWAY_ISSUER"):
        return None, "No trusted issuer configured. Signing in alone cannot verify the owner."
    try:
        policy = Policy.from_env({"GATEWAY_ORIGIN": ORIGIN, **env})
        if policy.origin != ORIGIN:
            raise ValueError("Wrong deployment origin")
    except (KeyError, OSError, ValueError, TypeError, UnsupportedAlgorithm):
        return None, "Verifier configuration invalid. Owner checks are disabled."
    return policy, "Checking signed identities against the owner supplied by Skaha."


def identity_result(policy, headers):
    if policy is None:
        return "Unavailable", "Unchecked"
    try:
        policy.authorize(headers)
    except WrongOwner:
        return "Yes", "No"
    except Denied:
        return "No", "Unchecked"
    return "Yes", "Yes"


def flags(request, policy):
    # The presence rows never inspect cookie or Authorization values.
    result = {name: header in request.headers for name, header in CHECKS.items()}
    origins = request.headers.getall("Origin", [])
    result["origin"] = None if not origins else origins == [ORIGIN]
    result["identity"], result["owner"] = identity_result(policy, request.headers)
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


def create_app(env):
    session = env["skaha_sessionid"]
    if not re.fullmatch(r"[a-zA-Z0-9_-]{1,64}", session):
        raise ValueError("Expected a Skaha session ID")
    target = f"{ORIGIN}/session/contrib/{session}/"
    login = LOGIN + "?" + urlencode({"target": target})
    html = (STATIC / "index.html").read_text().replace("{{login}}", login)
    policy, summary = verification(env)
    html = html.replace("{{summary}}", summary)
    script = (STATIC / "diagnostic.js").read_text()

    async def page(request):
        view = html
        for name, present in flags(request, policy).items():
            view = view.replace(
                "{{" + name + "}}", {True: "Yes", False: "No", None: "Absent"}.get(present, present)
            )
        return web.Response(text=view, content_type="text/html")

    async def javascript(request):
        return web.Response(text=script, content_type="application/javascript")

    async def socket(request):
        result = flags(request, policy)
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
        create_app(os.environ),
        host="0.0.0.0",
        port=5000,
        access_log=None,
        print=None,
    )
