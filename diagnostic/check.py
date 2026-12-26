"""Check the isolated container, or a local test server, with synthetic data only."""

import asyncio
import json
import sys
from urllib.parse import quote

import aiohttp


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
                "cookie": True,
                "authorization": True,
                "assertion": True,
                "origin": True,
            }
        async with client.ws_connect("/ws", origin="https://workloads.canfar.net") as ws:
            assert json.loads(await ws.receive_str()) == {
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


if __name__ == "__main__":
    if "--local" in sys.argv:
        from aiohttp.test_utils import TestServer
        from app import create_app

        async def local():
            async with TestServer(create_app("diagtest")) as server:
                await check(f"http://127.0.0.1:{server.port}")

        asyncio.run(local())
    else:
        asyncio.run(check("http://127.0.0.1:5000"))
