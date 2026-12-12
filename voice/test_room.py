"""Call lifecycle checks using only loopback sockets and synthetic participants."""

import asyncio
import json
import secrets
import unittest
from contextlib import asynccontextmanager
from itertools import product
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock, patch

import host
from aiohttp import ClientSession, WSCloseCode, WSMsgType, web
from aiohttp.test_utils import TestServer
from livekit import api, rtc
from room import CLIENT, TOPIC, Call


def make_call():
    return Call(
        SimpleNamespace(voice=SimpleNamespace(sample_rate=24000)),
        "test",
        secrets.token_urlsafe(40),
    )


browser = SimpleNamespace(identity=CLIENT, disconnect_reason=None)
departed = SimpleNamespace(
    identity=CLIENT, disconnect_reason=rtc.DisconnectReason.CLIENT_INITIATED
)
microphone = SimpleNamespace(kind=rtc.TrackKind.KIND_AUDIO)
say = SimpleNamespace(
    participant=browser, topic=TOPIC, data=b'{"kind":"say","text":"hello"}'
)


class CallLifecycleTest(unittest.IsolatedAsyncioTestCase):
    async def test_leaving_before_mic_publication_releases_the_call(self):
        call = make_call()
        call.left(browser)
        # A closed call must finish even when no track ever arrived.
        async with asyncio.timeout(1):
            await call.run()

    async def test_late_microphone_cannot_start_listening_during_disconnect(self):
        call = make_call()
        ready = AsyncMock()
        call.listen = AsyncMock()

        async def disconnect():
            call.subscribed(microphone, None, browser)

        call.room = SimpleNamespace(
            local_participant=SimpleNamespace(publish_data=ready),
            disconnect=disconnect,
        )
        call.left(browser)
        await call.run()
        await asyncio.gather(*call.tasks)
        ready.assert_not_called()
        call.listen.assert_not_called()
        self.assertIsNone(call.listener)
        self.assertFalse(call.tasks)

    async def test_late_speech_cannot_restart_playback_during_disconnect(self):
        call = make_call()
        call.say = AsyncMock()

        async def disconnect():
            call.received(say)

        call.room = SimpleNamespace(disconnect=disconnect)
        call.left(browser)
        await call.run()
        await asyncio.gather(*call.tasks)
        call.say.assert_not_called()
        self.assertIsNone(call.playback)
        self.assertFalse(call.tasks)

    async def test_only_the_matching_unpublished_connection_can_release_a_slot(self):
        call = make_call()
        call.room = AsyncMock()
        token = await call.start("unused")
        try:
            current = call.signal_opened(token)
            self.assertIsNone(call.signal_opened(""))
            self.assertIsNone(call.signal_opened(call.token("other")))
            call.signal_closed(object(), normal=True)
            self.assertFalse(call.closed.is_set())
            call.signal_closed(current, normal=True)
            self.assertTrue(call.closed.is_set())
        finally:
            await call.close()

    async def test_refresh_tracks_the_same_room_and_rejects_an_older_one(self):
        call = make_call()

        def refreshed(room):
            return (
                api.AccessToken(call.key, call.secret)
                .with_identity(CLIENT)
                .with_name("renewed")
                .with_grants(api.VideoGrants(room_join=True, room=room))
                .to_jwt()
            )

        try:
            original = call.signal_opened(call.token(CLIENT))
            self.assertIsNone(call.signal_opened(refreshed("previous")))
            renewed = call.signal_opened(refreshed(call.name))
            call.signal_closed(original, normal=True)
            call.left(browser)
            self.assertFalse(call.closed.is_set())
            call.signal_closed(renewed, normal=False)
            self.assertFalse(call.closed.is_set())
            retry = call.signal_opened(refreshed(call.name))
            call.signal_closed(retry, normal=True)
            self.assertTrue(call.closed.is_set())
        finally:
            await call.close()

    async def test_explicit_departure_survives_a_dropped_last_signal(self):
        call = make_call()
        try:
            handles = [call.signal_opened(call.token(CLIENT)) for _ in range(2)]
            call.left(departed)
            call.signal_closed(handles[0], normal=True)
            self.assertFalse(call.closed.is_set())
            call.signal_closed(handles[1], normal=False)
            self.assertTrue(call.closed.is_set())
        finally:
            await call.close()

    async def test_signaling_close_preserves_active_audio_until_leave(self):
        call = make_call()
        call.room = AsyncMock()
        token = await call.start("unused")
        connection = call.signal_opened(token)
        listening, speaking = asyncio.Event(), asyncio.Event()
        blocked = asyncio.Event()

        async def listen(_):
            listening.set()
            await blocked.wait()

        async def speak(_):
            speaking.set()
            await blocked.wait()

        call.listen, call.say = listen, speak
        try:
            call.subscribed(microphone, None, browser)
            call.received(say)
            async with asyncio.timeout(1):
                await listening.wait()
                await speaking.wait()
            call.signal_closed(connection, normal=True)
            self.assertFalse(call.closed.is_set())
        finally:
            call.left(browser)
            await call.run()
        self.assertTrue(call.listener.cancelled())
        self.assertTrue(call.playback.cancelled())
        self.assertFalse(call.tasks)


@asynccontextmanager
async def serve_helper(app):
    # The actual app lets the proxy finish its close handshake after a disconnect.
    runner = web.AppRunner(app, access_log=None, shutdown_timeout=1)
    await runner.setup()
    try:
        await web.TCPSite(runner, "127.0.0.1", 0).start()
        async with ClientSession(
            f"http://127.0.0.1:{runner.addresses[0][1]}"
        ) as client:
            yield client
    finally:
        await runner.cleanup()


class SignalingProxyTest(unittest.IsolatedAsyncioTestCase):
    async def test_session_reports_whether_the_server_provides_private_ice(self):
        for enabled in (False, True):
            async with self.proxy_session(use_server_ice=enabled) as fixture:
                _, start, _, _ = fixture
                async with await start() as response:
                    self.assertEqual(response.status, 200)
                    self.assertIs((await response.json())["useServerIce"], enabled)

    async def test_overlapping_connections_keep_the_call_until_the_last_close(self):
        for reconnect, first, upstream in product((False, True), (0, 1), (False, True)):
            with self.subTest(reconnect=reconnect, first=first, upstream=upstream):
                async with asyncio.timeout(5):
                    await self.check_overlap(reconnect, first, upstream)

    async def check_overlap(self, reconnect, first, upstream):
        async with self.proxy_session() as (calls, start, connect, finished):
            token = (await (await start()).json())["token"]
            call = next(iter(calls))
            sockets = [await connect(token), await connect(token, reconnect)]
            if upstream:
                call.left(departed)
                await sockets[first].send_bytes(b"close")
                self.assertEqual((await sockets[first].receive()).type, WSMsgType.CLOSE)
            else:
                await sockets[first].close()
            await finished.get()
            live = sockets[1 - first]
            await live.send_bytes(b"ping")
            self.assertEqual(await live.receive_bytes(), b"ping")
            competing_status = (await start()).status
            call.listen = AsyncMock()
            call.subscribed(microphone, None, browser)
            await asyncio.gather(*call.tasks)
            published = call.room.local_participant.publish_data
            await live.close()
            await finished.get()
            self.assertEqual((competing_status, published.await_count), (409, 1))
            self.assertEqual(json.loads(published.await_args.args[0])["kind"], "ready")
            self.assertFalse(call.closed.is_set())
            call.left(browser)
            await call.watcher

            # A new, unpublished attempt still releases on its last clean close.
            token = (await (await start()).json())["token"]
            remaining = [await connect(token), await connect(token, reconnect)]
            for i in (first, 1 - first):
                await remaining[i].close()
                await finished.get()
            self.assertEqual((await start()).status, 200)

    async def test_upstream_close_releases_the_slot_in_either_departure_order(self):
        for order in ("before", "after", "no participant"):
            with self.subTest(departure=order):
                async with asyncio.timeout(5), self.proxy_session() as fixture:
                    calls, start, connect, finished = fixture
                    token = (await (await start()).json())["token"]
                    call = next(iter(calls))
                    socket = await connect(token)
                    if order == "before":
                        call.left(departed)
                    await socket.send_bytes(b"close")
                    self.assertEqual((await socket.receive()).type, WSMsgType.CLOSE)
                    await finished.get()
                    self.assertEqual(socket.close_code, WSCloseCode.OK)
                    if order == "after":
                        call.left(departed)
                    self.assertEqual((await start()).status, 200)

    async def test_recoverable_server_close_keeps_the_pending_reconnect(self):
        async with asyncio.timeout(5), self.proxy_session() as fixture:
            _, start, connect, finished = fixture
            token = (await (await start()).json())["token"]
            socket = await connect(token)
            await socket.send_bytes(b"drop")
            self.assertEqual((await socket.receive()).type, WSMsgType.CLOSE)
            await finished.get()
            self.assertEqual((await start()).status, 409)
            resumed = await connect(token, resume=True)
            await resumed.close()
            await finished.get()
            self.assertEqual((await start()).status, 200)

    @asynccontextmanager
    async def proxy_session(self, *, use_server_ice=False):
        async def echo(request):
            ws = web.WebSocketResponse()
            await ws.prepare(request)
            async for message in ws:
                if message.data in (b"close", b"drop"):
                    await ws.close(
                        code=WSCloseCode.GOING_AWAY
                        if message.data == b"drop"
                        else WSCloseCode.OK
                    )
                    break
                await ws.send_bytes(message.data)
            return ws

        # Wait for the proxy to finish processing each closing handshake.
        finished = asyncio.Queue()

        @web.middleware
        async def observe(request, handler):
            response = await handler(request)
            if request.path == "/rtc/v1":
                finished.put_nowait(None)
            return response

        upstream = web.Application()
        upstream.router.add_get("/rtc/v1", echo)
        calls = set()
        speech = SimpleNamespace(voice=SimpleNamespace(sample_rate=24000))
        helper = host.application(
            None,
            speech,
            "http://127.0.0.1",
            "test",
            secrets.token_urlsafe(40),
            "",
            "local",
            calls,
            use_server_ice=use_server_ice,
        )
        helper.middlewares.insert(0, observe)
        async with TestServer(upstream) as server, serve_helper(helper) as client:
            headers = {"Host": "127.0.0.1", "X-CeeCee": "local"}

            async def start():
                return await client.post("/voice/session", headers=headers)

            async def connect(token, resume=False):
                params = {"access_token": token}
                if resume:
                    params["reconnect"] = "1"
                return await client.ws_connect(
                    "/rtc/v1", headers=headers, params=params
                )

            with (
                patch.object(host, "SIGNAL", f"{server.host}:{server.port}"),
                patch.object(rtc, "Room", side_effect=lambda: AsyncMock(on=Mock())),
            ):
                yield calls, start, connect, finished
