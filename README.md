# ceecee.dev

A voice frontend for working with your coding agent. Speak in a full-window view, open the code, and keep the same call and editable question beside the work. On a phone the question sits below the code.

**This is an unofficial fork of [T3 Code](https://github.com/pingdotgg/t3code). It is independent of T3 Tools, Inc., which does not maintain, endorse or sponsor it.**

## Get started

Point your coding assistant at [the ceecee.dev branch](https://github.com/avellan-ai/ceecee.dev/tree/ceecee.dev/nightly) and say

> Install ceecee.dev on my Mac. Keep Stable as it is, run the voice check, and show me how to open it in Nightly.

The [setup guide](voice/README.md) covers installation, mobile access and recovery. The first targets are Apple Silicon with T3 Code Nightly, Safari on iPhone and Chrome on Android. On Linux, Chromium and desktop WebKit both sent synthetic speech through LiveKit and played the reply. **Calls with a real microphone in Mac Safari, Mac Nightly and on physical phones remain unverified.** Card tests used a simulated provider connection.

## Try it

- Select **Test voice** in the browser and allow microphone access to hear your words repeated before pairing.
- Open a paired thread and tap the waveform. Try “show me the code”, “open threads” or “back to live”.
- Review your message or change a proposed answer before sending. T3 handles provider requests and approvals.

The frontend uses a self-hosted LiveKit room and on-host English speech models. Your existing coding provider still handles the work and its usual charges may apply. The source is public. Your host, pairing links, keys and calls stay private.

## Branches and credits

The `nightly` branch records the upstream Nightly used for this build. The `ceecee.dev/nightly` branch adds the frontend and local voice helper. To check out the voice version directly, run

```sh
git clone --single-branch --branch ceecee.dev/nightly https://github.com/avellan-ai/ceecee.dev.git
```

This repository is a showcase. We do not accept outside contributions, pull requests or review requests.

[Credits](CREDITS.md) · [MIT license](LICENSE) · [Upstream trademark policy](TRADEMARK.md) · [Upstream documentation](https://github.com/pingdotgg/t3code/tree/v0.1.16-nightly.20261211.6081/docs)
