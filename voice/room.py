"""One private LiveKit room for the browser and its local speech peer."""

import asyncio
import json
import secrets
from datetime import timedelta

from jwt import InvalidTokenError
from livekit import api, rtc

TOPIC = "ceecee.dev.v1"
PEER = "ceecee"
CLIENT = "browser"


class Call:
    def __init__(self, speech, key, secret):
        self.name = "cc-" + secrets.token_hex(16)
        self.speech, self.key, self.secret = speech, key, secret
        self.room = rtc.Room()
        self.closed = asyncio.Event()
        self._pending_signals = set()
        self._client_left = False
        self.tasks = set()
        self.playback = None
        self.listener = None
        self.context = ""
        self.source = rtc.AudioSource(speech.voice.sample_rate, 1, queue_size_ms=120)
        self.room.on("participant_disconnected", self.left)
        self.room.on("disconnected", lambda *_: self.closed.set())
        self.room.on("track_subscribed", self.subscribed)
        self.room.on("data_received", self.received)

    def token(self, identity):
        grants = api.VideoGrants(
            room_join=True,
            room=self.name,
            can_publish=True,
            can_subscribe=True,
            can_publish_data=True,
            can_publish_sources=["microphone"],
        )
        return (
            api.AccessToken(self.key, self.secret)
            .with_identity(identity)
            .with_ttl(timedelta(seconds=90))
            .with_grants(grants)
            .to_jwt()
        )

    async def start(self, url):
        async with asyncio.timeout(15):
            await self.room.connect(url, self.token(PEER))
            track = rtc.LocalAudioTrack.create_audio_track("CeeCee", self.source)
            options = rtc.TrackPublishOptions(source=rtc.TrackSource.SOURCE_MICROPHONE)
            await self.room.local_participant.publish_track(track, options)
        return self.token(CLIENT)

    def signal_opened(self, token):
        if self.closed.is_set() or self.listener is not None:
            return None
        # A reconnect can use a refreshed token. Only count sockets belonging to
        # this room's browser, and distinguish simultaneous uses of one token.
        try:
            claims = api.TokenVerifier(self.key, self.secret).verify(token)
        except (InvalidTokenError, ValueError):
            return None
        if (
            claims.identity != CLIENT
            or not claims.video
            or not claims.video.room_join
            or claims.video.room != self.name
        ):
            return None
        connection = object()
        self._pending_signals.add(connection)
        return connection

    def signal_closed(self, connection, *, normal):
        if connection not in self._pending_signals:
            return
        self._pending_signals.remove(connection)
        # Failed ICE need not produce a participant-left event. A dropped
        # transport can reconnect unless the browser explicitly left.
        if not self._pending_signals and (normal or self._client_left):
            self.closed.set()

    def spawn(self, job):
        task = asyncio.create_task(job)
        self.tasks.add(task)
        task.add_done_callback(self.finished)
        return task

    def finished(self, task):
        self.tasks.discard(task)
        if not task.cancelled() and task.exception() is not None:
            self.closed.set()

    def left(self, participant):
        if participant.identity != CLIENT:
            return
        if not self._pending_signals:
            self.closed.set()
        elif participant.disconnect_reason == rtc.DisconnectReason.CLIENT_INITIATED:
            # A replacement socket may still publish. Remember the departure
            # until the last pending socket closes or a microphone arrives.
            self._client_left = True

    def subscribed(self, track, publication, participant):
        if self.closed.is_set():
            return
        if participant.identity == CLIENT and track.kind == rtc.TrackKind.KIND_AUDIO:
            self._pending_signals.clear()
            self._client_left = False
            self.spawn(
                self.room.local_participant.publish_data(
                    json.dumps({"kind": "ready"}),
                    reliable=True,
                    topic=TOPIC,
                    destination_identities=[CLIENT],
                )
            )
            if self.listener:
                self.listener.cancel()
            self.listener = self.spawn(self.listen(track))

    def interrupt(self):
        if self.playback:
            self.playback.cancel()
        self.source.clear_queue()

    def received(self, packet):
        if (
            self.closed.is_set()
            or packet.topic != TOPIC
            or not packet.participant
            or packet.participant.identity != CLIENT
        ):
            return
        if len(packet.data) > 4096:
            return
        try:
            data = json.loads(packet.data)
        except (ValueError, RecursionError):
            return
        if not isinstance(data, dict):
            return
        kind, text = data.get("kind"), data.get("text")
        if kind == "context" and isinstance(text, str):
            self.context = text[:64]
            self.interrupt()
        if kind == "say" and isinstance(text, str) and text.strip():
            self.interrupt()
            self.playback = self.spawn(self.say(text[:650]))
        if kind == "stop":
            self.interrupt()
        if kind == "leave":
            self.closed.set()

    async def listen(self, track):
        stream = self.speech.recognizer.create_stream()
        audio = rtc.AudioStream(
            track, sample_rate=16000, num_channels=1, frame_size_ms=80
        )
        scope = self.context
        try:
            async for event in audio:
                if scope != self.context:
                    stream = self.speech.recognizer.create_stream()
                    scope = self.context
                text = await asyncio.to_thread(
                    self.speech.decode, stream, bytes(event.frame.data)
                )
                if text and scope and scope == self.context:
                    await self.room.local_participant.publish_data(
                        json.dumps(
                            {"kind": "heard", "text": text[:650], "context": scope}
                        ),
                        reliable=True,
                        topic=TOPIC,
                        destination_identities=[CLIENT],
                    )
        finally:
            await audio.aclose()

    async def say(self, text):
        rate, pcm = await asyncio.to_thread(self.speech.synthesize, text)
        step = rate // 50
        for pos in range(0, len(pcm), step):
            chunk = pcm[pos : pos + step]
            await self.source.capture_frame(
                rtc.AudioFrame(chunk.tobytes(), rate, 1, len(chunk))
            )
        await self.source.wait_for_playout()

    async def run(self):
        # A browser can leave before publishing its microphone. Honor a
        # disconnect immediately, retaining a deadline for abandoned sessions.
        def expire_without_audio():
            if self.listener is None:
                self.closed.set()

        expiry = asyncio.get_running_loop().call_later(45, expire_without_audio)
        try:
            await self.closed.wait()
        finally:
            expiry.cancel()
            await self.close()

    async def close(self):
        self.closed.set()
        self._pending_signals.clear()
        for task in list(self.tasks):
            task.cancel()
        await asyncio.gather(*self.tasks, return_exceptions=True)
        await self.room.disconnect()
        await self.source.aclose()
