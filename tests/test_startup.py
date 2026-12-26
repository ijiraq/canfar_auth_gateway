import asyncio
import sys

import pytest
from aiohttp import web
from aiohttp.test_utils import TestClient, TestServer
from cryptography.hazmat.primitives.serialization import Encoding, PublicFormat

from canfar_auth_gateway.__main__ import main, serve
from canfar_auth_gateway.identity import Policy
from canfar_auth_gateway.proxy import create_app


@pytest.fixture
def settings(policy, tmp_path):
    key = tmp_path / "test.pub"
    key.write_bytes(policy.key.public_bytes(Encoding.PEM, PublicFormat.SubjectPublicKeyInfo))
    return dict(
        skaha_username=policy.owner,
        skaha_sessionid=policy.session,
        GATEWAY_ORIGIN=policy.origin,
        GATEWAY_ISSUER=policy.issuer,
        GATEWAY_PUBLIC_KEY=str(key),
    )


def test_config(settings, policy):
    assert (
        Policy.from_env(settings).audience
        == "https://app.example.org/session/contrib/test-session/"
    )
    for name in settings:
        with pytest.raises(KeyError):
            Policy.from_env({k: v for k, v in settings.items() if k != name})
    for bad in [
        dict(GATEWAY_ORIGIN="http://invalid"),
        dict(GATEWAY_ORIGIN="https://invalid/site"),
        dict(skaha_sessionid="../other"),
        dict(skaha_username=""),
        dict(GATEWAY_ISSUER=""),
    ]:
        with pytest.raises(ValueError):
            Policy.from_env(settings | bad)
    for bad in [{}, dict(port=5000), dict(port=0), dict(port=80, socket_path="/tmp/nothing")]:
        with pytest.raises(ValueError):
            create_app(policy, **bad)


def test_fail_closed(settings, monkeypatch, tmp_path, capsys):
    for name, value in settings.items():
        monkeypatch.setenv(name, value)
    marker = tmp_path / "unexpected"
    monkeypatch.delenv("GATEWAY_PUBLIC_KEY")
    monkeypatch.setattr(
        sys,
        "argv",
        [
            "gateway",
            "--",
            sys.executable,
            "-c",
            "import pathlib,sys;pathlib.Path(sys.argv[1]).touch()",
            str(marker),
            "{socket}",
        ],
    )
    with pytest.raises(SystemExit) as status:
        main()
    assert status.value.code == 2
    assert "GATEWAY_PUBLIC_KEY" in capsys.readouterr().err
    assert not marker.exists()


async def test_private_socket(policy, signed, tmp_path):
    socket = str(tmp_path / "app.sock")

    async def respond(request):
        return web.Response(text="ok")

    backend = web.Application()
    backend.router.add_get("/", respond)
    runner = web.AppRunner(backend)
    await runner.setup()
    try:
        await web.UnixSite(runner, socket).start()
        async with TestClient(TestServer(create_app(policy, socket_path=socket))) as proxy:
            assert (await proxy.get("/")).status == 401
            assert await (await proxy.get("/", headers=signed())).text() == "ok"
    finally:
        await runner.cleanup()


async def test_supervisor_child_exit(policy, monkeypatch):
    monkeypatch.setenv("GATEWAY_ISSUER", policy.issuer)
    command = [
        sys.executable,
        "-c",
        "import os,sys;sys.exit(7 if 'GATEWAY_ISSUER' not in os.environ else 1)",
    ]
    status = await asyncio.wait_for(
        serve(create_app(policy, port=10001), command, host="127.0.0.1", port=0), 5
    )
    assert status == 7


async def test_supervised_private_backend(monkeypatch, policy, signed, tmp_path):
    from aiohttp import ClientSession

    # Observe the random loopback port without ever opening a public listener.
    ready = asyncio.get_running_loop().create_future()

    class LocalSite(web.TCPSite):
        async def start(self):
            await super().start()
            ready.set_result(self.port)

    monkeypatch.setattr(web, "TCPSite", LocalSite)
    socket = tmp_path / "backend.sock"
    code = """
import sys
from aiohttp import web
async def handler(request):
    return web.Response(text='smoke-ok')
app=web.Application()
app.router.add_get('/', handler)
web.run_app(app,path=sys.argv[1],print=None,access_log=None)
"""
    command = [sys.executable, "-I", "-c", code, str(socket)]
    task = asyncio.create_task(
        serve(create_app(policy, socket_path=str(socket)), command, host="127.0.0.1", port=0)
    )
    try:
        async with asyncio.timeout(10):
            port = await ready
            while not socket.is_socket():
                if task.done():
                    pytest.fail(f"backend exited with {task.result()}")
                await asyncio.sleep(0.05)
            url = f"http://127.0.0.1:{port}/"
            async with ClientSession() as browser:
                assert (await browser.get(url)).status == 401
                assert await (await browser.get(url, headers=signed())).text() == "smoke-ok"
    finally:
        task.cancel()
        await asyncio.gather(task, return_exceptions=True)
