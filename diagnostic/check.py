"""Check the isolated container, or a local test server, with synthetic data only."""

import asyncio
import json
import sys
import tempfile
import time
from pathlib import Path
from urllib.parse import quote

import aiohttp
import jwt
from aiohttp.test_utils import TestServer
from cryptography.hazmat.primitives.asymmetric import rsa
from cryptography.hazmat.primitives.serialization import Encoding, PublicFormat

from canfar_auth_gateway.identity import ASSERTION


async def check(base):
    async with aiohttp.ClientSession(base, trust_env=False) as client:
        for _ in range(50):
            try:
                async with client.get("/") as page:
                    assert page.status == 200
                    assert page.headers["Cache-Control"] == "no-store"
                    assert "Set-Cookie" not in page.headers
                    html = await page.text()
                    assert html.count("<td>No</td>") == 3
                    assert "<td>Absent</td>" in html
                    assert "{{" not in html
                    assert "No trusted issuer configured" in html
                    assert "<td>Unavailable</td>" in html and "<td>Unchecked</td>" in html
                    target = quote(
                        "https://workloads.canfar.net/session/contrib/diagtest/", safe=""
                    )
                    assert "login.html?target=" + target in html
                break
            except aiohttp.ClientConnectionError:
                await asyncio.sleep(0.2)
        else:
            raise RuntimeError("Diagnostic did not start")
        dummy = "synthetic-marker-for-test"
        headers = {
            "Authorization": "Bearer " + dummy,
            "Cookie": "sample=" + dummy,
            "X-Canfar-Session-Assertion": dummy,
            "Origin": "https://workloads.canfar.net",
            "X-Forwarded-Host": "untrusted.invalid",
        }
        async with client.get("/?target=https://untrusted.invalid", headers=headers) as page:
            html = await page.text()
            assert html.count("<td>Yes</td>") == 4
            assert dummy not in html and "untrusted.invalid" not in html
        async with client.get("/diagnostic.js") as script:
            assert script.status == 200 and "WebSocket" in await script.text()
        async with client.get("/app/app.py") as page:
            assert page.status == 404
        async with client.ws_connect("/ws", headers=headers) as ws:
            assert json.loads(await ws.receive_str()) == {
                "identity": "Unavailable",
                "owner": "Unchecked",
                "cookie": True,
                "authorization": True,
                "assertion": True,
                "origin": True,
            }
        async with client.ws_connect("/ws", origin="https://workloads.canfar.net") as ws:
            assert json.loads(await ws.receive_str()) == {
                "identity": "Unavailable",
                "owner": "Unchecked",
                "cookie": False,
                "authorization": False,
                "assertion": False,
                "origin": True,
            }
        try:
            async with client.ws_connect("/ws", origin="https://untrusted.invalid"):
                raise AssertionError("Cross-origin WebSocket allowed")
        except aiohttp.WSServerHandshakeError as exc:
            assert exc.status == 403
        async with client.get("/") as page:
            assert (await page.text()).count("<td>No</td>") == 3
    print("Passed HTTP, WebSocket, origin, fixed login target and non-disclosure checks")


async def verify_identities(create_app, origin):
    signer = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    owner = "fixture-owner"
    issuer = "https://synthetic.example.org"
    audience = origin + "/session/contrib/diagtest/"

    def assertion(**overrides):
        now = int(time.time())
        claims = dict(iss=issuer, sub=owner, aud=audience, iat=now, exp=now + 60)
        return jwt.encode(claims | overrides, signer, algorithm="RS256")

    with tempfile.TemporaryDirectory() as directory:
        key = Path(directory) / "test.pub"
        key.write_bytes(
            signer.public_key().public_bytes(Encoding.PEM, PublicFormat.SubjectPublicKeyInfo)
        )
        env = dict(
            skaha_sessionid="diagtest",
            skaha_username=owner,
            GATEWAY_ISSUER=issuer,
            GATEWAY_PUBLIC_KEY=str(key),
        )
        async with (
            TestServer(create_app(env)) as server,
            aiohttp.ClientSession(f"http://127.0.0.1:{server.port}", trust_env=False) as client,
        ):
            for token, verified, matched in [
                (None, "No", "Unchecked"),
                ("invalid", "No", "Unchecked"),
                (assertion(), "Yes", "Yes"),
                (assertion(sub=owner.upper()), "Yes", "No"),
                (assertion(sub="another-user"), "Yes", "No"),
                (assertion(aud=audience + "other"), "No", "Unchecked"),
                (assertion(iss="https://other.example.org"), "No", "Unchecked"),
                (
                    assertion(iat=int(time.time()) - 90, exp=int(time.time()) - 10),
                    "No",
                    "Unchecked",
                ),
                (None, "No", "Unchecked"),
            ]:
                headers = {
                    "Origin": origin,
                    "Cookie": "fixture=" + owner,
                    "X-Forwarded-User": owner,
                }
                if token:
                    headers[ASSERTION] = token
                async with client.get("/", headers=headers) as response:
                    assert response.status == 200
                    html = await response.text()
                    assert f"Identity verified</th><td>{verified}</td>" in html
                    assert f"skaha_username</code></th><td>{matched}</td>" in html
                    assert owner not in html and (not token or token not in html)
                async with client.ws_connect("/ws", headers=headers) as ws:
                    result = await ws.receive_json()
                    assert result == dict(
                        identity=verified,
                        owner=matched,
                        cookie=True,
                        origin=True,
                        authorization=False,
                        assertion=bool(token),
                    )
        for bad in [
            {"skaha_username": ""},
            {"GATEWAY_PUBLIC_KEY": "/no-such-key"},
            {"GATEWAY_ORIGIN": "https://other.example.org"},
        ]:
            async with (
                TestServer(create_app(env | bad)) as server,
                aiohttp.ClientSession() as client,
            ):
                async with client.get(
                    server.make_url("/"), headers={ASSERTION: assertion()}
                ) as response:
                    html = await response.text()
                    assert "<td>Unavailable</td>" in html and "<td>Unchecked</td>" in html
    print(
        "Passed signed owner, different visitor, missing or expired identity and configuration checks"
    )


async def run(local):
    if not local:
        sys.path.insert(0, "/app")
    from app import ORIGIN, create_app

    if local:
        env = dict(skaha_sessionid="diagtest", skaha_username="fixture-owner")
        async with TestServer(create_app(env)) as server:
            await check(f"http://127.0.0.1:{server.port}")
    else:
        await check("http://127.0.0.1:5000")
    await verify_identities(create_app, ORIGIN)


if __name__ == "__main__":
    asyncio.run(run("--local" in sys.argv))
