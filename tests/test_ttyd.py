"""Optional real ttyd integration. No shell, user credentials, or public listener."""

import asyncio
import os
import shutil
from pathlib import Path

import pytest
from aiohttp.test_utils import TestClient, TestServer

from canfar_auth_gateway.proxy import create_app


async def test_ttyd(tmp_path, policy, signed):
    binary = os.environ.get("TEST_TTYD") or shutil.which("ttyd")
    if not binary:
        pytest.skip("Set TEST_TTYD to a reviewed ttyd executable")
    socket = tmp_path / "webterm.sock"
    process = await asyncio.create_subprocess_exec(
        str(Path(binary).resolve()),
        "--interface",
        str(socket),
        "-w",
        str(tmp_path),
        "--",
        "/bin/cat",
        env={"HOME": str(tmp_path), "PATH": "/usr/bin:/bin"},
        cwd=tmp_path,
    )
    try:
        async with asyncio.timeout(10):
            while not socket.is_socket():
                assert process.returncode is None
                await asyncio.sleep(0.05)
            app = create_app(policy, socket_path=str(socket))
            async with TestClient(TestServer(app)) as browser:
                assert (await browser.get("/")).status == 401
                page = await browser.get("/", headers=signed())
                assert page.status == 200
                assert "text/html" in page.headers["Content-Type"]
                await page.read()
                assert (await browser.get("/token", headers=signed())).status == 200
                async with browser.ws_connect(
                    "/ws", protocols=["tty"], origin=policy.origin, headers=signed()
                ) as ws:
                    assert ws.protocol == "tty"
                    await ws.send_json({"AuthToken": "", "columns": 80, "rows": 24})
                    assert await ws.receive_bytes()
    finally:
        if process.returncode is None:
            process.terminate()
        try:
            await asyncio.wait_for(process.wait(), 3)
        except TimeoutError:
            process.kill()
            await process.wait()
