import type { Room, RemoteTrack } from "livekit-client";
import { create } from "zustand";

const topic = "ceecee.dev.v1";
const encoder = new TextEncoder();
const decoder = new TextDecoder();
type Status = "idle" | "joining" | "live" | "reconnecting" | "ended" | "failed";
interface View {
  status: Status;
  mode: "live" | "code";
  muted: boolean;
  readAloud: boolean;
  draft: { thread: string; text: string } | null;
  blocked: boolean;
  started: number;
  problem: "microphone" | "connection" | null;
}
const initial: View = {
  status: "idle",
  mode: "live",
  muted: false,
  readAloud: true,
  draft: null,
  blocked: false,
  started: 0,
  problem: null,
};
export const useCall = create<View>(() => initial);
const update = useCall.setState;
let session: SpeechCall | undefined;
type Packet = { kind: "context" | "say" | "stop"; text: string };
// Keep installation-specific exclusions in the private build environment.
const excludedThreads = String(import.meta.env.VITE_CEECEE_EXCLUDED_THREAD_IDS ?? "")
  .split(",")
  .map((entry) => entry.trim().toLowerCase())
  .filter(Boolean);

export function allowedThread(
  id: string,
  title: string,
  excluded: readonly string[] = excludedThreads,
) {
  const key = id.toLowerCase();
  return (
    !excluded.some((entry) => key.includes(entry)) && !/^voice call\s*·/iu.test(title.trimStart())
  );
}

class SpeechCall {
  room?: Room;
  pending?: MediaStream;
  audio?: RemoteTrack;
  abort = new AbortController();
  scope = "";
  receive: ((text: string) => void) | undefined;
  ready = false;

  async start() {
    const { Room, RoomEvent, Track, setLogLevel } = await import("livekit-client");
    if (this.abort.signal.aborted) return;
    setLogLevel("error");
    const room = (this.room = new Room({ disconnectOnPageLeave: true }));
    const controller = this.abort;
    const close = () => this.fail();
    room.on(RoomEvent.Disconnected, close);
    room.on(RoomEvent.ParticipantDisconnected, (p) => {
      if (p.identity === "ceecee") close();
    });
    room.on(RoomEvent.Reconnecting, () => {
      if (session === this) update({ status: "reconnecting" });
    });
    room.on(RoomEvent.Reconnected, () => {
      if (session === this) {
        update({ status: "live" });
        this.sync();
      }
    });
    room.on(RoomEvent.AudioPlaybackStatusChanged, () => {
      if (session === this) update({ blocked: !room.canPlaybackAudio });
    });
    room.on(RoomEvent.TrackSubscribed, (track, _pub, participant) => {
      if (session !== this || participant.identity !== "ceecee" || track.kind !== Track.Kind.Audio)
        return;
      this.audio = track;
      const el = track.attach();
      el.hidden = true;
      document.body.append(el);
    });
    room.on(RoomEvent.TrackUnsubscribed, (track) => {
      track.detach().forEach((el) => el.remove());
    });
    const ready = Promise.withResolvers<void>();
    room.on(RoomEvent.DataReceived, (bytes, sender, _kind, channel) => {
      if (
        session !== this ||
        channel !== topic ||
        sender?.identity !== "ceecee" ||
        bytes.length > 8192
      )
        return;
      let packet: unknown;
      try {
        packet = JSON.parse(decoder.decode(bytes));
      } catch {
        return;
      }
      if (!packet || typeof packet !== "object" || !("kind" in packet)) return;
      if (packet.kind === "ready") {
        ready.resolve();
        return;
      }
      if (
        packet.kind === "heard" &&
        "context" in packet &&
        packet.context === this.scope &&
        "text" in packet &&
        typeof packet.text === "string" &&
        !useCall.getState().muted
      ) {
        this.receive?.(packet.text);
      }
    });
    const input = await navigator.mediaDevices.getUserMedia({
      audio: { echoCancellation: true, noiseSuppression: true },
    });
    if (session !== this) {
      input.getTracks().forEach((track) => track.stop());
      return;
    }
    this.pending = input;
    const signal = controller.signal;
    const conf = await fetch("/ceecee.local.json", { cache: "no-store", signal });
    if (!conf.ok) throw new Error("No speech companion");
    const { base, access } = (await conf.json()) as { base: string; access: string };
    const endpoint = new URL(base);
    if (endpoint.origin !== location.origin && endpoint.hostname !== "127.0.0.1")
      throw new Error("Unexpected speech host");
    const res = await fetch(new URL("/voice/session", endpoint), {
      method: "POST",
      headers: { "X-CeeCee": access },
      signal,
    });
    if (!res.ok) throw new Error("Session unavailable");
    const { token } = (await res.json()) as { token: string };
    if (signal.aborted) return;
    endpoint.protocol = endpoint.protocol === "https:" ? "wss:" : "ws:";
    await room.connect(endpoint.origin, token, { rtcConfig: { iceServers: [] } });
    if (signal.aborted) {
      await room.disconnect();
      return;
    }
    const mic = input.getAudioTracks()[0];
    if (!mic) throw new Error("No audio input");
    await room.localParticipant.publishTrack(mic, { source: Track.Source.Microphone });
    await Promise.race([
      ready.promise,
      new Promise<void>((resolve) =>
        signal.addEventListener("abort", () => resolve(), { once: true }),
      ),
    ]);
    if (session !== this) return;
    this.ready = true;
    update({ status: "live", started: Date.now(), blocked: !room.canPlaybackAudio });
    this.sync();
  }
  fail(error?: unknown) {
    if (session !== this) return;
    const denied =
      error instanceof DOMException &&
      ["NotAllowedError", "NotFoundError", "NotReadableError"].includes(error.name);
    this.dispose();
    update({ status: "failed", problem: denied ? "microphone" : "connection" });
  }
  dispose() {
    if (session === this) session = undefined;
    this.abort.abort();
    this.ready = false;
    this.receive = undefined;
    this.pending?.getTracks().forEach((track) => track.stop());
    this.audio?.detach().forEach((el) => el.remove());
    void this.room?.disconnect();
  }
  send(packet: Packet) {
    if (!this.ready) return;
    void this.room?.localParticipant
      .publishData(encoder.encode(JSON.stringify(packet)), {
        reliable: true,
        topic,
        destinationIdentities: ["ceecee"],
      })
      .catch(() => this.fail());
  }
  sync() {
    this.send({ kind: "context", text: this.scope });
  }
}
export function startCall() {
  if (session) return;
  const next = (session = new SpeechCall());
  update({ ...initial, status: "joining" });
  const timer = window.setTimeout(() => next.fail(), 35000);
  next.abort.signal.addEventListener("abort", () => window.clearTimeout(timer), { once: true });
  void next
    .start()
    .catch((error: unknown) => next.fail(error))
    .finally(() => window.clearTimeout(timer));
}
export function endCall() {
  session?.dispose();
  update(initial);
}
let epoch = 0;
export function connectView(heard: (text: string) => void, target: string, binding: string) {
  const current = session;
  if (!current) return;
  current.scope = target && binding ? String(++epoch) : "";
  current.receive = heard;
  current.sync();
  return () => {
    if (current.receive === heard) {
      current.receive = undefined;
      current.scope = "";
      current.sync();
      window.setTimeout(() => {
        if (current === session && !current.receive) endCall();
      }, 1500);
    }
  };
}
export function speak(text: string) {
  session?.send({ kind: "say", text: text.slice(0, 620) });
}
export function stopSpeech() {
  session?.send({ kind: "stop", text: "" });
}
export function enablePlayback() {
  void session?.room?.startAudio().catch(() => update({ blocked: true }));
}
export function toggleMic() {
  const current = session;
  if (!current?.ready || !current.pending) return;
  const muted = !useCall.getState().muted;
  for (const track of current.pending.getAudioTracks()) track.enabled = !muted;
  update({ muted });
}
export function level() {
  const room = session?.room;
  return Math.max(
    room?.remoteParticipants.get("ceecee")?.audioLevel ?? 0,
    room?.localParticipant.audioLevel ?? 0,
  );
}
