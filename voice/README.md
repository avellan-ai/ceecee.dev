# Install ceecee.dev

Open the `ceecee.dev/nightly` checkout in your coding assistant and say **“Install ceecee.dev on my Mac. Keep Stable as it is, check the voice with test audio, then show me how to open it.”**

The first desktop target is Apple Silicon with T3 Code Nightly. Mobile web targets Safari on iPhone and Chrome on Android. A full call on physical phones, in Mac Safari or in Mac Nightly has not been verified. The microphone test can run before pairing, so you can check the sound without sending a prompt to a provider.

## For the installing assistant

1. Confirm this is the ceecee.dev voice branch and an Apple Silicon Mac. Look for the installed T3 Code Nightly and Homebrew. If needed, guide the owner through the official [Homebrew](https://brew.sh/) and [Nightly](https://github.com/pingdotgg/t3code/releases) installers. Keep the current Stable app, provider accounts, workspace and T3 settings intact.
2. From this folder’s parent run `./install`. It uses Homebrew for missing uv, npm and LiveKit tools, installs the pinned Node and pnpm locally, builds the pinned frontend and installs isolated local speech models. A generated voice sample must pass recognition before the current release changes. The user LaunchAgent then starts the voice service and checks its desktop endpoint. No LiveKit Cloud project, keys, paid speech subscription or Apple developer account is required. The user's existing T3 provider plan still applies.
3. In Nightly, use **View → Use Custom Frontend** with the exact folder the installer prints. Use **Command Shift G** to paste a folder path in a Mac file dialog. Nightly resolves the real directory, so repeat this selection after updates. Treat a custom frontend like a trusted app with access to this T3 session. Stable v0.1.15 lacks this picker. The fork targets v0.1.16-nightly.20261211.6081.
4. In an ordinary thread, tap the waveform. Let the owner handle microphone consent and their own T3 login. Check “show me the code”, “open threads” and “back to live”. A spoken message stays editable until **Send** or “send it”. A provider question can be changed before sending. Approvals stay in T3. The workspace uses the active T3 theme background during a call, with a bundled image as fallback. End the call after testing.
5. Report which paths actually passed and the one action the owner still needs, if any. Keep credentials, pairing links and audio out of chat, Git and logs.

### Private web access

On a private host with Tailscale already signed in, use `./install --cert PATH_TO_CERTIFICATE --key PATH_TO_PRIVATE_KEY` with existing PEM files for its Tailscale hostname. Only pass paths. No certificate is issued by this installer. If the private address is already available, open it directly on the phone. No phone build is needed. A fresh Mac without a private HTTPS certificate can still run Nightly locally. Do not publish a hostname, use a public tunnel or disable TLS checks.

Use the same personal Tailscale login on the phone and host. Keep the host awake. Open its printed HTTPS address, tap **Test voice**, say a short phrase, listen for the echo and tap **End test**. This exercises the real LiveKit path without a provider. For work, use **Settings → Sharing & access → Authorized clients → Create link** in the intended T3 environment. Paste the private pairing link in **Add pairing link** on the phone. Use a T3 address reachable over private HTTPS from that phone. Leave unrelated network access unchanged. A phone’s background audio and lock-screen behavior depend on its browser.

In desktop Safari, open the same private HTTPS address and click **Test voice**. Allow microphone access for this site. Wait for **Say a few words** before speaking. If the permission prompt is missing, check the site’s microphone permission in Safari and the browser’s microphone access in macOS. If the words appear without sound, choose **Enable audio** when offered. **End test** releases the microphone. No T3 pairing is needed for this test.

### What runs

With private HTTPS enabled, LiveKit listens on UDP 8746 on the host's Tailscale address. Any peer that can reach this port can use STUN without signing in to discover its own network address. TURN requires authentication and only permits relaying to the voice server on that host. This configuration was tested with LiveKit Server 1.14.0.

Without private HTTPS, the helper binds to loopback and the browser uses no STUN or TURN servers. The speech peer uses LiveKit's defaults, which can include public STUN servers.

The private per-user install lives in `~/Library/Application Support/ceecee.dev`. Its `current` link selects a release. Each release has its own Python environment, models and frontend. The helper generates temporary keys per process and a short-lived token for each call. It binds desktop signaling to loopback and only opens mobile HTTPS on the owner's Tailscale address if a certificate is configured. The frontend folder contains a local capability after startup. Never share that folder. Share only the source checkout.

The English voice uses [Sherpa ONNX](https://github.com/k2-fsa/sherpa-onnx), the [NeMo streaming recognizer](https://github.com/k2-fsa/sherpa-onnx/releases/tag/asr-models) and [Piper Lessac](https://github.com/k2-fsa/sherpa-onnx/releases/tag/tts-models). Downloaded model archives are checksum verified. Review their model cards before any redistribution. This is a local synthetic voice. The speech peer has no T3 credentials. It exchanges audio and scoped text with the frontend. T3 owns threads, questions, provider activity and permissions. Spoken commands are English.

### Recover

Use **View → Restore Bundled Frontend** in Nightly to switch back. Stop this helper with `launchctl bootout gui/$(id -u)/dev.ceecee.voice`. Move its plist from `~/Library/LaunchAgents/dev.ceecee.voice.plist` to a private backup to prevent the next login launch. Retain the install directory for rollback. To roll back an update, stop the helper, point the install’s `current` symlink back to the previous release printed during installation, bootstrap that same plist, and select the old frontend folder in Nightly. Do not delete user projects or alter the T3 database.

### Verification for maintainers

The test host uses `./install --prepare` with existing certificate paths and the user service in this directory. That path has only been exercised on Linux x86-64. A private prebuilt frontend can be provided with `--frontend` when its configured hosted URL matches the host. Use a new `--home` for a clean install check. Run `check.py` with the installed Python from the release to repeat the speech test. From apps/web, run `vp test run src/components/ChatView.browser.test.tsx -t "uses the T3 question draft|keeps voice out|keeps voice drafts"` to exercise native question drafts and the T3 response boundary with an isolated fixture.
