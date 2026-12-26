"""Exercise the image launcher inside a disposable, network-disabled container."""

import asyncio
import os
import tempfile
import time
from pathlib import Path

import jwt
from aiohttp import ClientConnectionError, ClientSession
from cryptography.hazmat.primitives.asymmetric import rsa
from cryptography.hazmat.primitives.serialization import Encoding, PublicFormat

from canfar_auth_gateway.identity import ASSERTION, Policy


async def check():
    if os.geteuid() == 0 or {p.name for p in Path("/sys/class/net").iterdir()} != {"lo"}:
        raise SystemExit("Requires an unprivileged container with --network none")
    if not __debug__:
        raise SystemExit("Enable Python assertions")
    # Simulate the image WORKDIR even if the outer profile changed directories.
    launcher = ["/skaha/startup.sh", "/skaha/webterm.sh"]
    with tempfile.TemporaryDirectory(dir="/tmp") as temp:
        env = dict(
            os.environ,
            HOME=temp,
            skaha_username="demo",
            skaha_sessionid="pilot",
            GATEWAY_ORIGIN="https://pilot.example.org",
            GATEWAY_ISSUER="https://issuer.example.org",
        )
        env.pop("GATEWAY_PUBLIC_KEY", None)
        child = await asyncio.create_subprocess_exec(
            *launcher, cwd="/", env=env, stderr=asyncio.subprocess.PIPE
        )
        try:
            _, err = await asyncio.wait_for(child.communicate(), 90)
            assert child.returncode == 2 and b"Missing required variable GATEWAY_PUBLIC_KEY" in err
        finally:
            if child.returncode is None:
                child.kill()
                await child.wait()
        signer = rsa.generate_private_key(public_exponent=65537, key_size=2048)
        key = Path(temp) / "issuer.pub"
        key.write_bytes(
            signer.public_key().public_bytes(Encoding.PEM, PublicFormat.SubjectPublicKeyInfo)
        )
        env["GATEWAY_PUBLIC_KEY"] = str(key)
        policy = Policy.from_env(env)

        def headers(subject):
            now = int(time.time())
            claims = dict(
                iss=policy.issuer, sub=subject, aud=policy.audience, iat=now, exp=now + 60
            )
            return {ASSERTION: jwt.encode(claims, signer, algorithm="RS256")}

        child = await asyncio.create_subprocess_exec(*launcher, cwd="/", env=env)
        try:
            async with asyncio.timeout(120), ClientSession("http://127.0.0.1:5000") as browser:
                while True:
                    assert child.returncode is None, "Launcher exited early"
                    try:
                        async with browser.get("/") as denied:
                            assert denied.status == 401
                        async with browser.get("/", headers=headers("different")) as wrong:
                            assert wrong.status == 403
                        async with browser.get("/", headers=headers(policy.owner)) as page:
                            if page.status != 502:
                                assert page.status == 200 and page.content_type == "text/html"
                                await page.read()
                                break
                    except ClientConnectionError:
                        pass
                    await asyncio.sleep(0.25)
                async with browser.ws_connect(
                    "/ws", protocols=["tty"], origin=policy.origin, headers=headers(policy.owner)
                ) as ws:
                    assert ws.protocol == "tty"
                    await ws.send_json({"AuthToken": "", "columns": 80, "rows": 24})
                    assert await ws.receive_bytes()
                    # Confirm tmux started. Never print terminal output or send shell input.
                    for _ in range(50):
                        probe = await asyncio.create_subprocess_exec(
                            "/usr/bin/tmux",
                            "-L",
                            "lsst-webterm",
                            "has-session",
                            "-t",
                            "lsst",
                            env=env,
                            stderr=asyncio.subprocess.DEVNULL,
                        )
                        if await probe.wait() == 0:
                            break
                        await asyncio.sleep(0.1)
                    else:
                        raise RuntimeError("tmux session missing")
        finally:
            if child.returncode is None:
                child.terminate()
                await asyncio.wait_for(child.wait(), 15)
        assert child.returncode == 0
    print("Verified closed startup, visitor denial, owner HTTP and WebSocket, tmux and shutdown")


if __name__ == "__main__":
    asyncio.run(check())
