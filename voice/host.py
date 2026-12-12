"""Private static T3 frontend, short-lived LiveKit sessions and local speech."""

import argparse
import asyncio
import contextlib
import ipaddress
import json
import os
import secrets
import signal
import ssl
import sys
import tempfile
from pathlib import Path

from aiohttp import ClientSession, WSCloseCode, WSMsgType, web
from room import Call
from speech import Speech

LOOPBACK = "127.0.0.1"
SIGNAL = "127.0.0.1:17890"
DESKTOP = "t3code://app"
PORT = 8746


async def tailscale(*args):
    process = await asyncio.create_subprocess_exec(
        "tailscale",
        *args,
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.DEVNULL,
    )
    try:
        stdout, _ = await asyncio.wait_for(process.communicate(), 5)
        if process.returncode:
            raise RuntimeError("Check the Tailscale login on this computer")
        return json.loads(stdout)
    finally:
        if process.returncode is None:
            process.kill()
            await process.wait()


async def network():
    status = await tailscale("status", "--json")
    node = status["Self"]
    login = status["User"][str(node["UserID"])]["LoginName"]
    ip = next(
        ip for ip in node["TailscaleIPs"] if ipaddress.ip_address(ip).version == 4
    )
    name = node["DNSName"].rstrip(".")
    if (
        node.get("Tags")
        or not login
        or not name.endswith(".ts.net")
        or status["BackendState"] != "Running"
    ):
        raise RuntimeError("Sign in to Tailscale on a personal, untagged device")
    return name, ip, login


def local_uid_matches(transport):
    def address(pair):
        addr, port = pair[:2]
        packed = ipaddress.ip_address(addr).packed
        return f"{int.from_bytes(packed, sys.byteorder):08X}:{port:04X}"

    try:
        peer = address(transport.get_extra_info("peername"))
        local = address(transport.get_extra_info("sockname"))
        matches = [
            parts[7]
            for line in Path("/proc/net/tcp").read_text().splitlines()
            if len(parts := line.split()) > 7 and parts[1:4] == [peer, local, "01"]
        ]
        return matches == [str(os.getuid())]
    except (OSError, TypeError, ValueError):
        return False


async def owner(peer, login):
    try:
        if ipaddress.ip_address(peer) not in ipaddress.ip_network("100.64.0.0/10"):
            return False
        data = await tailscale("whois", "--json", peer)
        return (
            not data["Node"].get("Tags") and data["UserProfile"]["LoginName"] == login
        )
    except (OSError, ValueError, TimeoutError, RuntimeError, KeyError, TypeError):
        return False


@contextlib.asynccontextmanager
async def server(binary, ip, key, secret):
    settings = {
        "port": 17890,
        "bind_addresses": [LOOPBACK],
        "keys": {key: secret},
        "rtc": {
            "node_ip": ip,
            # LiveKit rewrites each listener to node_ip. If two sockets become
            # one ICE candidate, the loopback socket can win and strand VPN peers.
            "enable_loopback_candidate": ip == LOOPBACK,
            "udp_port": 17892,
            "tcp_port": 0,
            "ips": {"includes": [f"{ip}/32"]},
        },
        "logging": {"level": "error"},
    }
    if ip != LOOPBACK:
        # Browsers can hide every local address behind mDNS. LiveKit's UDP
        # listener lets them discover a route on the same private network.
        peer = ipaddress.IPv4Network(f"{ip}/32")
        others = ipaddress.IPv4Network("0.0.0.0/0").address_exclude(peer)
        # LiveKit falls back to public STUN when a join omits UDP TURN.
        settings["rtc"]["stun_servers"] = [f"{ip}:{PORT}"]
        settings["turn"] = {
            "enabled": True,
            "bind_addresses": [ip],
            "udp_port": PORT,
            "tls_port": 0,
            # LiveKit limits local relays to its media ports. Also exclude
            # every other host, including addresses outside private ranges.
            "allow_restricted_peer_cidrs": [str(peer)],
            "deny_peer_cidrs": [str(net) for net in others] + ["::/0"],
        }
    with tempfile.TemporaryDirectory(prefix="ceecee-") as directory:
        config = Path(directory) / "room.yaml"
        config.write_text(json.dumps(settings))
        worker = await asyncio.create_subprocess_exec(
            str(binary),
            "--config",
            str(config),
            stdout=asyncio.subprocess.DEVNULL,
            stderr=asyncio.subprocess.DEVNULL,
        )
        try:
            async with asyncio.timeout(12):
                while worker.returncode is None:
                    try:
                        _, writer = await asyncio.open_connection(LOOPBACK, 17890)
                        writer.close()
                        await writer.wait_closed()
                        break
                    except OSError:
                        await asyncio.sleep(0.1)
                else:
                    ports = (
                        "17890 and 17892"
                        if ip == LOOPBACK
                        else f"17890, 17892 and UDP {PORT}"
                    )
                    raise RuntimeError(
                        f"Local LiveKit failed to start. Check ports {ports}."
                    )
            yield worker
        finally:
            if worker.returncode is None:
                worker.terminate()
                try:
                    await asyncio.wait_for(worker.wait(), 5)
                except TimeoutError:
                    worker.kill()
                    await worker.wait()


async def forward(source, destination):
    async for msg in source:
        if msg.type == WSMsgType.BINARY:
            await destination.send_bytes(msg.data)
        elif msg.type == WSMsgType.TEXT:
            await destination.send_str(msg.data)
        else:
            break


async def proxy(request, calls):
    # LiveKit v1 signals over a WebSocket, with separate validation/region probes.
    target = "http://" + SIGNAL + request.rel_url.raw_path_qs
    headers = {
        k: v
        for k, v in request.headers.items()
        if k.lower() in {"authorization", "content-type"}
    }
    async with ClientSession() as client:
        downstream = web.WebSocketResponse(heartbeat=25)
        if not downstream.can_prepare(request).ok:
            async with client.request(
                request.method,
                target,
                headers=headers,
                data=await request.read(),
                allow_redirects=False,
            ) as result:
                return web.Response(
                    status=result.status,
                    body=await result.read(),
                    content_type=result.content_type,
                )
        call = next(iter(calls), None)
        connection = (
            call.signal_opened(request.query.get("access_token", "")) if call else None
        )
        upstream = None
        jobs = []
        try:
            upstream = await client.ws_connect(target, headers=headers)
            await downstream.prepare(request)
            jobs = [
                asyncio.create_task(forward(src, dst))
                for src, dst in [(upstream, downstream), (downstream, upstream)]
            ]
            await asyncio.wait(jobs, return_when=asyncio.FIRST_COMPLETED)
        finally:
            upstream_failed = upstream is not None and upstream.close_code not in (
                None,
                WSCloseCode.OK,
            )
            try:
                for job in jobs:
                    job.cancel()
                await asyncio.gather(*jobs, return_exceptions=True)
                if downstream.prepared:
                    await downstream.close()
            finally:
                # When LiveKit closes first, the browser's close code is only
                # available after its handshake. Always unregister this socket.
                if connection is not None:
                    call.signal_closed(
                        connection,
                        normal=not upstream_failed
                        and downstream.close_code == WSCloseCode.OK,
                    )
                if upstream is not None:
                    await upstream.close()
        return downstream


def application(
    root,
    speech,
    base,
    key,
    secret,
    login,
    desktop_access,
    calls,
    *,
    use_server_ice=False,
):
    access = secrets.token_urlsafe(32)
    authority = base.split("//", 1)[1]
    desktop = not login
    cors = {
        "Access-Control-Allow-Origin": DESKTOP,
        "Access-Control-Allow-Methods": "POST, OPTIONS",
        "Access-Control-Allow-Headers": "X-CeeCee",
        "Cache-Control": "no-store",
    }

    @web.middleware
    async def gate(request, handler):
        if request.host != authority:
            raise web.HTTPForbidden()
        if login:
            local = request.remote == request.transport.get_extra_info("sockname")[0]
            if local and (
                sys.platform != "linux"
                or not await asyncio.to_thread(local_uid_matches, request.transport)
            ):
                raise web.HTTPForbidden()
            if not request.secure or not await owner(request.remote, login):
                raise web.HTTPForbidden()
        elif request.remote != LOOPBACK:
            raise web.HTTPForbidden()
        origin = request.headers.get("Origin")
        if origin and origin != base and not (desktop and origin == DESKTOP):
            raise web.HTTPForbidden()
        if request.method == "OPTIONS" and request.path == "/voice/session" and desktop:
            return web.Response(status=204, headers=cors)
        if request.path == "/voice/session":
            expected = desktop_access if desktop else access
            provided = request.headers.get("X-CeeCee", "")
            if not provided.isascii() or not secrets.compare_digest(provided, expected):
                raise web.HTTPForbidden()
        try:
            result = await handler(request)
        except web.HTTPException:
            raise
        except Exception:  # noqa: BLE001 - redact tokens in transport errors
            # Never log SDK exception strings or request URLs containing room credentials.
            raise web.HTTPBadGateway(text="Voice service unavailable") from None
        result.headers["Referrer-Policy"] = "no-referrer"
        result.headers["X-Content-Type-Options"] = "nosniff"
        result.headers["X-Frame-Options"] = "DENY"
        return result

    async def signal_route(request):
        return await proxy(request, calls)

    async def session(request):
        for current in tuple(calls):
            if current.closed.is_set() and hasattr(current, "watcher"):
                await asyncio.shield(current.watcher)
        if calls:
            return web.Response(status=409, headers=cors if desktop else {})
        call = Call(speech, key, secret)
        calls.add(call)

        async def watch():
            try:
                await call.run()
            finally:
                calls.discard(call)

        try:
            token = await call.start("ws://" + SIGNAL)
        except BaseException:
            calls.discard(call)
            await call.close()
            raise
        call.watcher = asyncio.create_task(watch())
        return web.json_response(
            {"token": token, "useServerIce": use_server_ice},
            headers=cors if desktop else {"Cache-Control": "no-store"},
        )

    async def serve(request):
        if desktop:
            raise web.HTTPNotFound()
        if request.path == "/ceecee.local.json":
            return web.json_response(
                {"base": base, "access": access}, headers={"Cache-Control": "no-store"}
            )
        path = (root / request.path.lstrip("/")).resolve()
        if (
            path.suffix == ".map"
            or not path.is_relative_to(root)
            or path.name.startswith(".")
            or path.name == "ceecee.local.json"
        ):
            raise web.HTTPNotFound()
        if not path.is_file():
            if path.suffix and "text/html" not in request.headers.get("Accept", ""):
                raise web.HTTPNotFound()
            path = root / "index.html"
        return web.FileResponse(path, headers={"Cache-Control": "no-cache"})

    async def shutdown(_app):
        for call in list(calls):
            if hasattr(call, "watcher"):
                call.watcher.cancel()
                await asyncio.gather(call.watcher, return_exceptions=True)

    app = web.Application(middlewares=[gate], client_max_size=32768)
    app.on_shutdown.append(shutdown)
    app.router.add_post("/voice/session", session)
    app.router.add_route("*", "/rtc", signal_route)
    app.router.add_route("*", "/rtc/{path:.*}", signal_route)
    app.router.add_get("/{path:.*}", serve)
    return app


async def reload_certificate(context, cert, key_file):
    stamp = cert.stat().st_mtime_ns
    while True:
        await asyncio.sleep(1800)
        try:
            latest = cert.stat().st_mtime_ns
            if latest != stamp:
                context.load_cert_chain(cert, key_file)
                stamp = latest
        except OSError:
            # Keep the last good certificate if renewal is in progress.
            continue


async def main(folder, binary, cert, key_file):
    root = (folder / "frontend").resolve(strict=True)
    if not (root / "index.html").is_file():
        raise RuntimeError("Build the frontend before launching")
    speech = Speech(folder / "models")
    key, secret, access = (
        "cc" + secrets.token_hex(8),
        secrets.token_urlsafe(40),
        secrets.token_urlsafe(32),
    )
    hostname, ip, login = await network() if cert else ("", LOOPBACK, "")
    local = "http://127.0.0.1:8747"
    endpoint = root / "ceecee.local.json"
    # Replace the desktop key atomically when the companion is restarted.
    temporary = folder / ".desktop.new"
    temporary.write_text(json.dumps({"base": local, "access": access}))
    temporary.replace(endpoint)
    calls = set()
    stop = asyncio.Event()
    for sig in (signal.SIGTERM, signal.SIGINT):
        asyncio.get_running_loop().add_signal_handler(sig, stop.set)
    async with (
        server(binary, ip, key, secret) as worker,
        contextlib.AsyncExitStack() as stack,
    ):

        async def serve(base, addr, port, context=None, user=""):
            runner = web.AppRunner(
                application(
                    root,
                    speech,
                    base,
                    key,
                    secret,
                    user,
                    access,
                    calls,
                    use_server_ice=ip != LOOPBACK,
                ),
                access_log=None,
                shutdown_timeout=3,
            )
            await runner.setup()
            stack.push_async_callback(runner.cleanup)
            await web.TCPSite(runner, addr, port, ssl_context=context).start()

        await serve(local, LOOPBACK, 8747)
        if cert:
            context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
            context.load_cert_chain(cert, key_file)
            renewal = asyncio.create_task(reload_certificate(context, cert, key_file))
            stack.callback(renewal.cancel)
            base = f"https://{hostname}:{PORT}"
            await serve(base, ip, PORT, context, login)
            print("Private mobile web:", base, flush=True)
        print("Nightly frontend:", root, flush=True)
        jobs = [asyncio.create_task(stop.wait()), asyncio.create_task(worker.wait())]
        await asyncio.wait(jobs, return_when=asyncio.FIRST_COMPLETED)
        for job in jobs:
            job.cancel()
        if not stop.is_set():
            raise RuntimeError("Local LiveKit stopped")


if __name__ == "__main__":
    os.umask(0o077)
    parser = argparse.ArgumentParser()
    parser.add_argument("--home", type=Path, required=True)
    parser.add_argument("--livekit", required=True)
    parser.add_argument("--cert", type=Path)
    parser.add_argument("--key", type=Path)
    args = parser.parse_args()
    asyncio.run(main(args.home, args.livekit, args.cert, args.key))
