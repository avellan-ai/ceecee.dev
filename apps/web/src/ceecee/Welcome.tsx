import { AddEnvironmentDialog } from "../components/settings/AddEnvironmentDialog";
import { T, useGT } from "gt-react";
import { AudioLines, PhoneOff, Volume2 } from "lucide-react";
import { useLayoutEffect, useState } from "react";
import { Button } from "../components/ui/button";
import { Cloud } from "./Cloud";
import { connectView, enablePlayback, endCall, speak, startCall, useCall } from "./call";

/** Prove the microphone, private media path and speech peer before pairing with a provider. */
export function Welcome() {
  const gt = useGT();
  const { status, blocked, problem } = useCall();
  const [phrase, setPhrase] = useState("");
  const [open, setOpen] = useState(false);
  const [pairingError, setPairingError] = useState<string | null>(null);
  const testing = status !== "idle" && status !== "failed";
  // oxlint-disable-next-line t3code/no-unreasoned-state-sync -- discard the test audio scope on navigation
  useLayoutEffect(() => {
    if (!testing) return;
    return connectView(
      (text) => {
        setPhrase(text);
        speak(text);
      },
      "test",
      "echo",
    );
  }, [testing]);
  return (
    <section
      data-ceecee="welcome"
      className="dark flex min-h-0 flex-1 flex-col items-center justify-center-safe gap-5 overflow-y-auto scrollbar-gutter-both bg-voice-canvas px-5 py-8 text-center text-balance text-foreground"
    >
      <div className="h-[clamp(140px,31dvh,320px)] w-full max-w-md shrink-0">
        <Cloud />
      </div>
      <div className="grid max-w-sm gap-2">
        <h1 className="text-3xl font-medium tracking-tight text-ceecee">ceecee.dev</h1>
        <p className="min-h-12 leading-6 wrap-anywhere" role="status">
          {problem === "microphone"
            ? gt`Allow microphone access and try again.`
            : problem
              ? gt`Can’t reach the voice helper. Check that it’s running.`
              : testing
                ? status === "live"
                  ? phrase || gt`Say a few words. I’ll repeat them back.`
                  : gt`Connecting…`
                : gt`Try my voice before connecting T3 Code.`}
        </p>
      </div>
      {testing ? (
        <div className="flex flex-wrap justify-center gap-2">
          {blocked ? (
            <Button onClick={enablePlayback}>
              <Volume2 />
              <T>Enable audio</T>
            </Button>
          ) : null}
          <Button variant="destructive" className="min-h-11" onClick={endCall}>
            <PhoneOff />
            <T>End test</T>
          </Button>
        </div>
      ) : (
        <Button
          className="min-h-11"
          onClick={() => {
            setPhrase("");
            startCall();
          }}
        >
          <AudioLines />
          <T>Test voice</T>
        </Button>
      )}
      {!testing ? (
        <div className="mt-2 grid w-full max-w-sm justify-items-center gap-4 border-t border-border pt-5">
          <p className="text-sm leading-5 text-muted-foreground">
            <T>
              On your computer, open T3 Code → Settings → Sharing &amp; access → Authorized clients.
              Create a link, then add it here.
            </T>
          </p>
          <AddEnvironmentDialog
            trigger={
              <Button variant="secondary" className="min-h-11">
                <T>Add pairing link</T>
              </Button>
            }
            open={open}
            onOpenChange={setOpen}
            routeTarget={null}
            savedEnvironments={[]}
            error={pairingError}
            onErrorChange={setPairingError}
          />
        </div>
      ) : (
        <p className="text-sm text-muted-foreground">
          <T>This test stays out of your threads.</T>
        </p>
      )}
    </section>
  );
}
