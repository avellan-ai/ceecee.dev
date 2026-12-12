import { useNavigate } from "@tanstack/react-router";
import {
  AudioLines,
  Check,
  CodeXml,
  List,
  Mic,
  MicOff,
  PhoneOff,
  Volume2,
  VolumeX,
} from "lucide-react";
import { T, useGT } from "gt-react";
import { useEffect, useLayoutEffect, useRef, useState } from "react";
import { createPortal } from "react-dom";
import {
  usePendingUserInputDraft,
  type usePendingThreadRequests,
} from "../components/chat/usePendingThreadRequests";
import { Button } from "../components/ui/button";
import { Input } from "../components/ui/input";
import { useSidebar } from "../components/ui/sidebar";
import { useStableCallback } from "../hooks/useStableCallback";
import { useQuietThreadShells } from "../state/entities";
import { buildThreadRouteParams } from "../threadRoutes";
import {
  allowedThread,
  connectView,
  enablePlayback,
  endCall,
  speak,
  startCall,
  stopSpeech,
  toggleMic,
  useCall,
} from "./call";
import { Cloud } from "./Cloud";

type Requests = ReturnType<typeof usePendingThreadRequests>;
type Props = Parameters<typeof usePendingUserInputDraft>[0] & {
  title: string;
  canSend: boolean;
  responding: boolean;
  busy: boolean;
  loaded: boolean;
  reply: { id: string; text: string } | undefined;
  docked: boolean;
  onDiff: () => void;
  onSend: (text: string) => boolean;
  onToggle: Requests["onSelectActivePendingUserInputOption"];
  onEdit: Requests["onChangeActivePendingUserInputCustomAnswer"];
  onAdvance: () => void;
  onBack: () => void;
};

function clean(text: string) {
  return text
    .replace(/\x60\x60\x60[\s\S]*?\x60\x60\x60/gu, "")
    .replace(/\[([^\]]+)\]\([^)]+\)/gu, "$1")
    .replace(/https?:\/\/\S+/gu, "")
    .replace(/[*_#\x60]/gu, "")
    .trim()
    .slice(0, 480);
}
function words(text: string) {
  return text
    .trim()
    .toLowerCase()
    .replace(/[^\p{L}\p{N} ]+/gu, " ")
    .replace(/\s+/gu, " ")
    .trim();
}

export function CallButton() {
  const gt = useGT();
  const status = useCall((s) => s.status);
  if (status !== "idle") return null;
  return (
    <span className="mr-1 shrink-0 [-webkit-app-region:no-drag]">
      <Button
        variant="ghost"
        size="icon"
        aria-label={gt`Call CeeCee`}
        title={gt`Call CeeCee`}
        onClick={startCall}
      >
        <AudioLines className="text-ceecee" />
      </Button>
    </span>
  );
}

function Elapsed({ start }: { start: number }) {
  const [elapsed, setElapsed] = useState(0);
  // oxlint-disable-next-line t3code/no-unreasoned-state-sync -- the elapsed call clock follows wall time
  useEffect(() => {
    if (!start) return;
    const timer = window.setInterval(
      () => setElapsed(Math.floor((Date.now() - start) / 1000)),
      1000,
    );
    return () => window.clearInterval(timer);
  }, [start]);
  return (
    <time className="text-xs text-muted-foreground tabular-nums">
      {Math.floor(elapsed / 60)}:{String(elapsed % 60).padStart(2, "0")}
    </time>
  );
}

export function VoicePanel(props: Props) {
  const gt = useGT();
  const { mode, status, muted, started, blocked, problem } = useCall();
  const live = mode === "live";
  const { isMobile, setOpen, setOpenMobile } = useSidebar();
  const navigate = useNavigate();
  const threads = useQuietThreadShells();
  const { activePendingProgress: progress } = usePendingUserInputDraft(props);
  const q = progress?.activeQuestion;
  const request = props.activePendingUserInput;
  const thread = JSON.stringify([props.environmentId, props.activeThreadId]);
  const { draft, readAloud: autoSpeak } = useCall();
  const typed = draft?.thread === thread ? draft.text : "";
  const setTyped = (text: string) => useCall.setState({ draft: { thread, text } });
  const [note, setNote] = useState("");
  const [matches, setMatches] = useState("");

  const target = JSON.stringify([
    props.environmentId,
    props.activeThreadId,
    request?.requestId,
    q?.id,
  ]);
  const disabled = !props.canSend || props.responding || status !== "live";
  const reply = clean(props.reply?.text ?? "");
  const last = useRef({ loaded: props.loaded, id: props.reply?.id });
  const questionRead = useRef("");
  const title = props.title;
  const showThreads = () => {
    if (isMobile) setOpenMobile(true);
    else setOpen(true);
  };
  const code = (diff: boolean) => {
    useCall.setState({ mode: "code" });
    if (!isMobile) showThreads();
    else setOpenMobile(false);
    if (diff) props.onDiff();
  };
  function candidates(name: string) {
    return threads.filter(
      (t) =>
        t.environmentId === props.environmentId &&
        t.archivedAt === null &&
        allowedThread(t.id, t.title) &&
        words(t.title).includes(name),
    );
  }
  function openThread(t: (typeof threads)[number]) {
    setMatches("");
    setNote("");
    code(false);
    if (isMobile) setOpenMobile(false);
    void navigate({
      to: "/$environmentId/$threadId",
      params: buildThreadRouteParams({ environmentId: t.environmentId, threadId: t.id }),
    });
  }
  function submit() {
    if (disabled) return;
    if (q) {
      if (progress?.canAdvance) props.onAdvance();
      return;
    }
    if (!typed.trim()) return;
    if (props.onSend(typed.trim())) {
      setTyped("");
      setNote("");
    } else setNote(gt`Review the current draft or approval in Code before sending.`);
  }
  function command(text: string) {
    const input = words(text);
    if (!input) return;
    setNote("");
    setMatches("");
    if (/^(show (me )?(the )?(code|diff|changes)|go deeper|code mode)$/.test(input)) {
      code(true);
      return;
    }
    if (/^(live|full screen|back to live|live mode)$/.test(input)) {
      if (isMobile) setOpenMobile(false);
      useCall.setState({ mode: "live" });
      return;
    }
    if (/^(show|open) (the )?(threads|thread list)$/.test(input)) {
      code(false);
      showThreads();
      return;
    }
    if (input === "stop speaking") {
      stopSpeech();
      return;
    }
    if (input === "read that" || input === "read it back") {
      speak(q?.question ?? reply);
      return;
    }
    if (input === "mute") {
      toggleMic();
      return;
    }
    if (/^open (?:thread )?./.test(input)) {
      const term = input.replace(/^open (thread )?/u, "");
      const list = candidates(term);
      if (list.length === 1 && list[0]) openThread(list[0]);
      else if (list.length) setMatches(term);
      else setNote(gt`No matching thread here. Try “show threads”.`);
      return;
    }
    if (disabled) {
      setNote(gt`Open Code to review this thread.`);
      return;
    }
    if (
      input === "send" ||
      input === "send it" ||
      input === "submit answer" ||
      (q && input === "next question")
    ) {
      submit();
      return;
    }
    if (q) {
      if (input === "previous question" || input === "go back") {
        props.onBack();
        return;
      }
      const pick = input.replace(/^(option|choose|pick) /u, "");
      const ordinals = ["one", "two", "three", "four", "five", "six", "seven", "eight", "nine"];
      const option = q.options.find(
        (opt, i) =>
          words(opt.label) === pick ||
          String(i + 1) === pick ||
          ordinals[i] === pick ||
          String.fromCharCode(97 + i) === pick,
      );
      if (option) {
        const value = option.value ?? option.label;
        if (q.multiSelect || !progress?.selectedOptionValues.includes(value))
          props.onToggle(q.id, value);
      } else if (q.allowCustomAnswer !== false) props.onEdit(q.id, text);
      else setNote(gt`Pick one of the listed answers.`);
      return;
    }
    setTyped(text);
  }
  const heard = useStableCallback(command);
  const binding = status === "joining" ? "joining" : "active";
  // oxlint-disable-next-line t3code/no-unreasoned-state-sync -- reset transcription when the active question changes
  useLayoutEffect(() => connectView(heard, target, binding), [target, binding, heard]);
  // oxlint-disable-next-line t3code/no-unreasoned-state-sync -- speak a newly completed provider reply once, never the thread history
  useEffect(() => {
    const previous = last.current;
    last.current = { loaded: props.loaded, id: props.reply?.id };
    if (status !== "live" || !autoSpeak || !props.loaded) return;
    if (q) {
      if (questionRead.current !== target) {
        questionRead.current = target;
        speak(
          clean(
            [q.question, ...q.options.map((opt, i) => String(i + 1) + ". " + opt.label)].join(" "),
          ),
        );
      }
      return;
    }
    if (previous.loaded && previous.id !== props.reply?.id && reply) speak(reply);
  }, [autoSpeak, props.loaded, props.reply?.id, reply, status, q, target]);
  const line =
    problem === "microphone"
      ? gt`Allow microphone access and try again.`
      : problem
        ? gt`Can’t reach the voice helper. Check that it’s running.`
        : status === "joining"
          ? gt`Connecting…`
          : status === "reconnecting"
            ? gt`Reconnecting…`
            : props.busy
              ? gt`Working in this thread…`
              : q
                ? gt`Your provider has a question.`
                : reply || gt`Try “show me the code” or “open threads”.`;
  const panel = (
    <section
      aria-label="ceecee.dev"
      data-ceecee={mode}
      className={
        live
          ? "fixed inset-0 z-[90] flex min-h-0 flex-col bg-voice-canvas pt-safe text-foreground dark"
          : "flex min-h-0 shrink-0 flex-col overflow-hidden border-border bg-background max-sm:w-full max-sm:max-h-[46dvh] max-sm:border-t " +
            (props.docked
              ? "max-h-[46%] w-full border-t"
              : "sm:w-[clamp(19rem,25vw,29rem)] sm:border-l")
      }
    >
      <div className="flex shrink-0 items-center justify-between gap-1 p-2 sm:px-4">
        <strong className="pl-1 text-sm tracking-tight text-ceecee">ceecee.dev</strong>
        <div className="flex items-center gap-1">
          <Button
            variant={live ? "secondary" : "ghost"}
            size="sm"
            onClick={() => useCall.setState({ mode: "live" })}
          >
            <AudioLines />
            <T>Live</T>
          </Button>
          <Button variant={live ? "ghost" : "secondary"} size="sm" onClick={() => code(true)}>
            <CodeXml />
            <T>Code</T>
          </Button>
          <Button
            variant="ghost"
            size="icon"
            aria-label={gt`Show threads`}
            onClick={() => command("show threads")}
          >
            <List />
          </Button>
        </div>
      </div>
      <div
        className={
          "flex min-h-0 flex-1 flex-col items-center gap-3 overflow-y-auto overscroll-contain px-4 py-2 " +
          (live ? "justify-center-safe sm:flex-row sm:gap-[5vw] sm:px-[7vw]" : "")
        }
      >
        <div
          className={
            live
              ? "flex w-full shrink-0 flex-col items-center sm:w-[48%]"
              : "flex w-full items-center gap-2 sm:flex-col"
          }
        >
          <div
            className={
              live
                ? "h-[clamp(8rem,28dvh,18rem)] w-full sm:h-[48dvh]"
                : "size-12 shrink-0 sm:size-24"
            }
          >
            <Cloud />
          </div>
          <div className="min-w-0 text-center">
            <div className="flex items-center justify-center gap-2 text-xs">
              <span className="font-medium text-ceecee">CeeCee</span>
              <Elapsed start={started} />
            </div>
            <p
              aria-live="polite"
              className={
                "mx-auto mt-1 max-w-lg leading-tight text-balance wrap-anywhere " +
                (live
                  ? "max-h-[14dvh] overflow-auto text-xl font-medium tracking-tight sm:text-3xl"
                  : "line-clamp-3 text-sm")
              }
            >
              {note || line}
            </p>
          </div>
        </div>
        <div
          className={"flex w-full shrink-0 flex-col gap-2 " + (live ? "max-w-lg sm:w-[43%]" : "")}
        >
          <button
            className="truncate text-left text-sm text-muted-foreground"
            onClick={() => code(false)}
          >
            {title}
          </button>
          {matches ? (
            <div className="grid gap-2">
              <strong>
                <T>Which thread?</T>
              </strong>
              {candidates(matches).map((t) => (
                <button
                  className="text-left text-sm underline"
                  key={t.id}
                  onClick={() => openThread(t)}
                >
                  {t.title}
                </button>
              ))}
            </div>
          ) : null}
          {q && progress && request ? (
            <div
              key={target}
              className="grid gap-3 rounded-2xl border bg-card p-3.5 text-card-foreground"
            >
              <div className="flex items-center justify-between gap-2 text-xs text-muted-foreground">
                <span>{q.header}</span>
                <span>
                  {progress.questionIndex + 1} / {request.questions.length}
                </span>
              </div>
              <h2 className="text-base font-medium leading-snug">{q.question}</h2>
              {q.options.map((opt, index) => {
                const value = opt.value ?? opt.label,
                  selected =
                    !progress.usingCustomAnswer && progress.selectedOptionValues.includes(value);
                return (
                  <button
                    type="button"
                    disabled={disabled}
                    key={value}
                    aria-pressed={selected}
                    onClick={() => props.onToggle(q.id, value)}
                    className="flex min-h-11 items-center gap-2 rounded-xl border bg-muted/50 p-2 text-left text-sm aria-pressed:border-ceecee/60 aria-pressed:bg-ceecee/10"
                  >
                    <span className="grid size-6 shrink-0 place-items-center rounded-md bg-foreground/10">
                      {selected ? <Check size={16} /> : String.fromCharCode(65 + index)}
                    </span>
                    <span>
                      <b className="font-medium">{opt.label}</b>
                      {opt.description ? (
                        <span className="block text-xs text-muted-foreground">
                          {opt.description}
                        </span>
                      ) : null}
                    </span>
                  </button>
                );
              })}
              {q.allowCustomAnswer !== false ? (
                <Input
                  aria-label={gt`Your answer`}
                  placeholder={gt`Use my own words`}
                  value={progress.customAnswer}
                  disabled={disabled}
                  onChange={(e) => props.onEdit(q.id, e.target.value)}
                />
              ) : null}
              <div className="flex justify-end gap-2">
                {progress.questionIndex > 0 ? (
                  <Button variant="ghost" onClick={props.onBack} disabled={disabled}>
                    <T>Back</T>
                  </Button>
                ) : null}
                <Button
                  disabled={
                    disabled ||
                    !progress.canAdvance ||
                    (progress.isLastQuestion && !progress.isComplete)
                  }
                  onClick={submit}
                >
                  {progress.isLastQuestion ? <T>Send answer</T> : <T>Next</T>}
                </Button>
              </div>
            </div>
          ) : status === "live" ? (
            <form
              className="flex gap-2"
              onSubmit={(e) => {
                e.preventDefault();
                submit();
              }}
            >
              <Input
                value={typed}
                onChange={(e) => setTyped(e.target.value)}
                aria-label={gt`Message to the provider`}
                placeholder={gt`Speak or type a message`}
              />
              <Button type="submit" disabled={disabled || !typed.trim()}>
                <T>Send</T>
              </Button>
            </form>
          ) : null}
        </div>
      </div>
      <div className="flex shrink-0 items-center justify-center flex-wrap gap-2 px-2 pt-3 pb-safe mb-3">
        {blocked ? (
          <Button onClick={enablePlayback}>
            <T>Enable audio</T>
          </Button>
        ) : null}
        {status === "failed" ? (
          <Button onClick={startCall}>
            <T>Retry</T>
          </Button>
        ) : (
          <>
            <Button
              disabled={status !== "live"}
              variant="secondary"
              aria-label={muted ? gt`Unmute` : gt`Mute`}
              onClick={toggleMic}
            >
              {muted ? <MicOff /> : <Mic />}
              {muted ? <T>Unmute</T> : <T>Mute</T>}
            </Button>
            <Button
              variant="ghost"
              size="icon"
              aria-label={gt`Read replies aloud`}
              aria-pressed={autoSpeak}
              onClick={() => {
                if (autoSpeak) stopSpeech();
                useCall.setState({ readAloud: !autoSpeak });
              }}
            >
              {autoSpeak ? <Volume2 /> : <VolumeX />}
            </Button>
          </>
        )}
        <Button variant="destructive" aria-label={gt`End call`} onClick={endCall}>
          <PhoneOff />
        </Button>
      </div>
    </section>
  );
  return live ? createPortal(panel, document.body) : panel;
}
