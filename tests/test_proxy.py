import asyncio
import time

import jwt
import pytest
from aiohttp import WSMsgType, WSServerHandshakeError, web
from aiohttp.test_utils import TestClient, TestServer
from cryptography.hazmat.primitives.asymmetric import rsa

from canfar_auth_gateway.identity import ASSERTION
from canfar_auth_gateway.proxy import create_app


@pytest.fixture
def seen():
    return []


@pytest.fixture
async def client(seen, policy):
    async def backend(request):
        seen.append((request.raw_path, request.headers, await request.read()))
        if request.path == "/redirect":
            raise web.HTTPFound("/forbidden")
        if request.path == "/ws":
            ws = web.WebSocketResponse(protocols=["tty"])
            await ws.prepare(request)
            async for msg in ws:
                if msg.type == WSMsgType.TEXT:
                    await ws.send_str(msg.data)
                else:
                    await ws.send_bytes(msg.data)
            return ws
        return web.Response(
            body=b"ok", headers={"Set-Cookie": "session=fake", "Access-Control-Allow-Origin": "*"}
        )

    app = web.Application()
    app.router.add_route("*", "/{path:.*}", backend)
    async with TestServer(app) as upstream:
        async with TestClient(TestServer(create_app(policy, port=upstream.port))) as proxy:
            yield proxy


async def test_no_ambient_identity(client, seen, signed):
    wrong_key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    for index, headers in enumerate(
        [
            {},
            {"Authorization": "Bearer dummy", "Cookie": "SSO=dummy", "X-Forwarded-User": "owner"},
            {ASSERTION: "broken"},
            {ASSERTION: jwt.encode({}, key=None, algorithm="none")},
            signed(key=wrong_key),
        ]
    ):
        response = await client.get("/assets/index.js", headers=headers)
        assert response.status == 401, index
        assert response.headers["Cache-Control"] == "no-store"
    assert not seen


@pytest.mark.parametrize("claim", ["iss", "iat", "aud", "exp", "sub"])
async def test_required(client, seen, signed, claim):
    assert (await client.get("/", headers=signed(omit=claim))).status == 401
    assert not seen


async def test_claims(client, seen, signed, policy):
    now = int(time.time())
    for claims in [
        dict(iss="https://other.example.org"),
        dict(aud=policy.origin + "/session/contrib/other/"),
        dict(aud=[policy.audience]),
        dict(exp=now - 1, iat=now - 5),
        dict(iat=now + 30),
        dict(exp=now + 1200),
        dict(exp=str(now + 60)),
        dict(iat=[]),
    ]:
        assert (await client.get("/", headers=signed(**claims))).status == 401
    assert (await client.get("/", headers=signed(sub="Owner"))).status == 403
    assert not seen


async def test_request_filter(client, seen, signed, policy):
    headers = signed() | {
        "Cookie": "SSO=fake",
        "Authorization": "Bearer fake",
        "X-Real-IP": "fake",
        "X-Forwarded-User": "fake",
        "Host": "other.invalid",
        "Origin": policy.origin,
    }
    response = await client.post("/api?x=1&x=2", headers=headers, data=b"sample")
    assert await response.read() == b"ok"
    assert not {"Set-Cookie", "Access-Control-Allow-Origin"}.intersection(response.headers)
    assert response.headers["Cache-Control"] == "no-store"
    [(path, sent, body)] = seen
    assert (path, body) == ("/api?x=1&x=2", b"sample")
    assert sent["Host"].startswith("127.0.0.1:")
    for name in headers.keys() - {"Host"}:
        assert name not in sent


async def test_browser_checks(client, seen, signed):
    assert (await client.post("/", headers=signed())).status == 403
    assert (
        await client.get("/", headers=signed() | {"Origin": "https://other.invalid"})
    ).status == 403
    assert (
        await client.get("/", headers=signed() | {"Sec-Fetch-Site": "cross-site"})
    ).status == 403
    assert (await client.get("/%2Fother.invalid/", headers=signed())).status == 400
    assert not seen


async def test_redirects_never_followed(client, seen, signed, policy):
    assert (await client.get("/redirect", headers=signed())).status == 502
    with pytest.raises(WSServerHandshakeError) as error:
        await client.ws_connect("/redirect", headers=signed(), origin=policy.origin)
    assert error.value.status == 502
    assert [x[0] for x in seen] == ["/redirect", "/redirect"]


async def test_upgrade_checks(client, seen, signed, policy):
    for headers, origin, status in [
        ({}, policy.origin, 401),
        (signed(sub="other"), policy.origin, 403),
        (signed(), None, 403),
        (signed(), "https://other.invalid", 403),
    ]:
        with pytest.raises(WSServerHandshakeError) as error:
            await client.ws_connect("/ws", headers=headers, origin=origin)
        assert error.value.status == status
    assert not seen


async def test_terminal(client, seen, signed, policy):
    headers = signed(exp=int(time.time()) + 2) | {
        "Cookie": "dummy=1",
        "Authorization": "Bearer dummy",
    }
    async with client.ws_connect(
        "/ws", protocols=["tty"], headers=headers, origin=policy.origin
    ) as ws:
        assert ws.protocol == "tty"
        await ws.send_str("hello")
        assert await ws.receive_str() == "hello"
        await ws.send_bytes(b"\x00\x80")
        assert await ws.receive_bytes() == b"\x00\x80"
        assert all(k not in seen[0][1] for k in headers)
        closed = await asyncio.wait_for(ws.receive(), 4)
        assert closed.type == WSMsgType.CLOSE and closed.data == 1008


async def test_duplicate_headers_on_wire(client, seen, signed):
    # ClientSession can coalesce differently cased names before transmission.
    reader, writer = await asyncio.open_connection("127.0.0.1", client.server.port)
    good = signed()[ASSERTION]
    try:
        data = (
            "GET / HTTP/1.1\r\nHost: localhost\r\n"
            f"{ASSERTION}: {good}\r\n{ASSERTION.lower()}: {good}\r\n"
            "Connection: close\r\n\r\n"
        )
        writer.write(data.encode("ascii"))
        await writer.drain()
        assert (await reader.readline()).startswith(b"HTTP/1.1 401")
        assert not seen
    finally:
        writer.close()
        await writer.wait_closed()


async def test_visitor_sequence(client, seen, signed, policy):
    """Recheck identity on each navigation and upgrade, even on a reused connection."""
    browser = {"Cookie": "sample=fixture", "X-Forwarded-User": policy.owner}
    for headers, expected in [
        ({}, 401),
        (browser, 401),
        (browser | signed(), 200),
        (browser | signed(sub="visitor"), 403),
        (browser | signed(aud=policy.origin + "/session/contrib/elsewhere/"), 401),
        (browser, 401),  # after logout the front end no longer vouches for the visitor
    ]:
        hits = len(seen)
        async with client.get("/", headers=headers) as page:
            assert page.status == expected
            assert "sample=fixture" not in await page.text()
        if expected == 200:
            async with client.ws_connect(
                "/ws", headers=headers, origin=policy.origin, protocols=["tty"]
            ) as ws:
                await ws.send_str("owner")
                assert await ws.receive_str() == "owner"
            assert len(seen) == hits + 2
            for _, forwarded, _ in seen[hits:]:
                assert all(name not in forwarded for name in headers)
        else:
            with pytest.raises(WSServerHandshakeError) as failed:
                await client.ws_connect("/ws", headers=headers, origin=policy.origin)
            assert failed.value.status == expected
            assert len(seen) == hits
