"""Launch a contributed application behind the gateway, with no fallback listener."""

import argparse
import asyncio
import logging
import os
import signal
import tempfile
from contextlib import suppress

from aiohttp import web
from cryptography.exceptions import UnsupportedAlgorithm

from .identity import Policy
from .proxy import create_app


async def stop_child(child):
    if child.returncode is None:
        with suppress(ProcessLookupError):
            os.killpg(child.pid, signal.SIGTERM)
        try:
            await asyncio.wait_for(child.wait(), 5)
        except TimeoutError:
            with suppress(ProcessLookupError):
                os.killpg(child.pid, signal.SIGKILL)
            await child.wait()


async def serve(app, command, *, host="0.0.0.0", port=5000):
    # Keep request details (including malformed headers) out of the session logs.
    logger = logging.Logger("gateway.http")
    logger.addHandler(logging.NullHandler())
    runner = web.AppRunner(
        app,
        access_log=None,
        logger=logger,
        handler_cancellation=True,
        auto_decompress=False,
        shutdown_timeout=3,
    )
    loop = asyncio.get_running_loop()
    stopping = asyncio.Event()
    for sig in (signal.SIGINT, signal.SIGTERM):
        loop.add_signal_handler(sig, stopping.set)
    try:
        await runner.setup()
        await web.TCPSite(runner, host, port).start()
        env = {k: v for k, v in os.environ.items() if not k.startswith("GATEWAY_")}
        child = await asyncio.create_subprocess_exec(*command, env=env, start_new_session=True)
        stopped = asyncio.create_task(stopping.wait())
        exited = asyncio.create_task(child.wait())
        try:
            await asyncio.wait([stopped, exited], return_when=asyncio.FIRST_COMPLETED)
            return child.returncode if exited.done() else 0
        finally:
            stopped.cancel()
            await stop_child(child)
            await asyncio.gather(stopped, exited, return_exceptions=True)
    finally:
        await runner.cleanup()
        for sig in (signal.SIGINT, signal.SIGTERM):
            loop.remove_signal_handler(sig)


def main():
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument(
        "--app-port", type=int, help="Use a loopback-only backend instead of {socket}"
    )
    parser.add_argument("command", nargs=argparse.REMAINDER, help="-- PROGRAM [ARG ...]")
    args = parser.parse_args()
    command = args.command
    if command[:1] == ["--"]:
        command = command[1:]
    if not command or ("{socket}" in command) != (args.app_port is None):
        parser.error("Supply a foreground command with a {socket} argument or use --app-port")
    try:
        policy = Policy.from_env(os.environ)
    except KeyError as error:
        parser.error(f"Missing required variable {error.args[0]}")
    except (ValueError, TypeError, UnsupportedAlgorithm, OSError):
        parser.error("Invalid session settings, issuer, origin or public key")
    with tempfile.TemporaryDirectory(prefix="canfar-gateway-", dir="/tmp") as directory:
        socket = f"{directory}/app.sock" if args.app_port is None else None
        try:
            app = create_app(policy, socket_path=socket, port=args.app_port)
            result = asyncio.run(
                serve(app, [socket if arg == "{socket}" else arg for arg in command])
            )
        except (ValueError, OSError):
            parser.error("Cannot configure backend, bind listener or launch application")
        raise SystemExit(result if result >= 0 else 128 - result)


if __name__ == "__main__":
    main()
