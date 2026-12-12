"""Prepare an isolated, versioned ceecee.dev install. Never modify the user's T3 settings."""

import argparse
import hashlib
import json
import os
import platform
import plistlib
import shlex
import shutil
import ssl
import subprocess
import sys
import tarfile
import tempfile
import time
import urllib.request
from pathlib import Path

SOURCE = Path(__file__).resolve().parent
REPO = SOURCE.parent
MAC = sys.platform == "darwin"
HOME = Path.home()
ROOT = HOME / ("Library/Application Support" if MAC else ".local/share") / "ceecee.dev"
ASR = "sherpa-onnx-nemo-streaming-fast-conformer-ctc-en-480ms-int8"
TTS = "vits-piper-en_US-lessac-medium-int8"
SPEECH_URL = "https://github.com/k2-fsa/sherpa-onnx/releases/download/"
MODELS = [
    (
        "asr.tar.bz2",
        SPEECH_URL + "asr-models/" + ASR + ".tar.bz2",
        "1510194bbf4f10f5551d128e9052cdf2ada586a3763f7debf82388acc8a0645b",
    ),
    (
        "tts.tar.bz2",
        SPEECH_URL + "tts-models/" + TTS + ".tar.bz2",
        "f1c6d0295cf16087b05f80fdca5b44daca5cd78e2c425d419a42ba34929805f9",
    ),
]
LIVEKIT = (
    "lk-server.tar.gz",
    "https://github.com/livekit/livekit/releases/download/v1.14.0/livekit_1.14.0_linux_amd64.tar.gz",
    "9e1e8fccab70d0b5c0c9a507e94d0935fa8aead7aeef9bb4140a1127a1af793b",
)


def run(*cmd, **kw):
    return subprocess.run(list(map(str, cmd)), check=True, **kw)


def asset(cache, spec, dest):
    name, url, digest = spec
    archive = cache / name
    if not archive.exists():
        temp = cache / (name + ".partial")
        run(
            "curl",
            "--proto",
            "=https",
            "--proto-redir",
            "=https",
            "--fail",
            "--silent",
            "--show-error",
            "--location",
            "--retry",
            "3",
            "--output",
            temp,
            url,
        )
        temp.replace(archive)
    with archive.open("rb") as data:
        if hashlib.file_digest(data, "sha256").hexdigest() != digest:
            raise RuntimeError(f"Checksum mismatch. Remove {archive} and retry.")
    with tarfile.open(archive) as tar:
        tar.extractall(dest, filter="data")


def frontend(cache, url):
    # Use the fork's declared runtime, independent of the owner's normal Node installation.
    tools = cache / "tools"
    metadata = json.loads((REPO / "package.json").read_text())
    node = metadata["engines"]["node"]
    pnpm = metadata["packageManager"]
    if not shutil.which("npm"):
        raise RuntimeError("Install npm first")
    run(
        "npm",
        "install",
        "--prefix",
        tools,
        "--no-audit",
        "--no-fund",
        f"node@{node}",
        pnpm,
        cwd=cache,
    )
    env = {
        key: value
        for key, value in os.environ.items()
        if not key.startswith(("VITE_", "T3CODE_", "VERCEL_"))
    }
    env.update(
        PATH=f"{tools}/node_modules/.bin:{env['PATH']}",
        CI="1",
        VITE_HOSTED_APP_URL=url,
        NODE_OPTIONS="--max-old-space-size=6500",
    )
    run("pnpm", "install", "--frozen-lockfile", cwd=REPO, env=env)
    run(REPO / "node_modules/.bin/vp", "build", cwd=REPO / "apps/web", env=env)
    return REPO / "apps/web/dist"


def activate(root, release):
    current = root / "current"
    pending = root / "next"
    pending.unlink(missing_ok=True)
    pending.symlink_to(release)
    pending.replace(current)


def launch_agent(root):
    service = "dev.ceecee.voice"
    domain = "gui/" + str(os.getuid())
    plist = HOME / "Library/LaunchAgents" / (service + ".plist")
    plist.parent.mkdir(exist_ok=True, parents=True)
    content = {
        "Label": service,
        "ProgramArguments": [str(root / "current/start")],
        "RunAtLoad": True,
        "KeepAlive": {"SuccessfulExit": False},
        "ThrottleInterval": 15,
        "StandardErrorPath": str(root / "service.log"),
    }
    if (
        plist.exists()
        and plistlib.loads(plist.read_bytes()).get("ProgramArguments")
        != content["ProgramArguments"]
    ):
        raise RuntimeError(f"An unrelated LaunchAgent already exists at {plist}")
    plist.write_bytes(plistlib.dumps(content))
    subprocess.run(
        ["launchctl", "bootout", f"{domain}/{service}"],
        check=False,
        stderr=subprocess.DEVNULL,
    )
    run("launchctl", "bootstrap", domain, plist)


def check_desktop(root):
    endpoint = root / "current/frontend/ceecee.local.json"
    for _ in range(90):
        if endpoint.exists():
            try:
                req = urllib.request.Request(
                    "http://127.0.0.1:8747/voice/session",
                    method="OPTIONS",
                    headers={"Origin": "t3code://app"},
                )
                with urllib.request.urlopen(req, timeout=2) as response:
                    if response.status == 204:
                        return
            except OSError:
                pass
        time.sleep(0.5)
    raise RuntimeError("Voice helper did not start. Check the private service log.")


def main():
    os.umask(0o077)
    parser = argparse.ArgumentParser()
    parser.add_argument("--home", default=ROOT, type=Path)
    parser.add_argument("--cache", type=Path)
    parser.add_argument(
        "--frontend", type=Path, help="Use an already built web folder for this host"
    )
    parser.add_argument(
        "--cert", type=Path, help="Existing certificate for your Tailscale hostname"
    )
    parser.add_argument("--key", type=Path, help="Private key file for that hostname")
    parser.add_argument(
        "--prepare", action="store_true", help="Stage only, without starting services"
    )
    args = parser.parse_args()
    if bool(args.cert) != bool(args.key):
        parser.error("Supply both --cert and --key for mobile web")
    if not MAC and not args.prepare:
        parser.error("Use --prepare on the private Linux test host")
    root = args.home.resolve()
    root.mkdir(mode=0o700, parents=True, exist_ok=True)
    if root.stat().st_uid != os.getuid() or root.stat().st_mode & 0o077:
        raise RuntimeError("Use a private folder owned by you")
    cache = (args.cache or root / "cache").resolve()
    cache.mkdir(parents=True, exist_ok=True)
    url = ""
    network_args = []
    if args.cert:
        cli = (
            shutil.which("tailscale")
            or "/Applications/Tailscale.app/Contents/MacOS/Tailscale"
        )
        info = json.loads(run(cli, "status", "--json", capture_output=True).stdout)
        if info["BackendState"] != "Running" or info["Self"].get("Tags"):
            raise RuntimeError(
                "Sign in to Tailscale with your personal account on this computer"
            )
        hostname = info["Self"]["DNSName"].rstrip(".")
        if not hostname.endswith(".ts.net"):
            raise RuntimeError("A private Tailscale hostname is required")
        ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER).load_cert_chain(args.cert, args.key)
        url = f"https://{hostname}:8746"
        network_args = ["--cert", args.cert.resolve(), "--key", args.key.resolve()]
    dist = (args.frontend or frontend(cache, url)).resolve(strict=True)
    if not (dist / "index.html").is_file() or (dist / "ceecee.local.json").exists():
        raise RuntimeError("Use a clean build of apps/web/dist")
    release = Path(tempfile.mkdtemp(prefix="release-", dir=root))
    for file in ["host.py", "room.py", "speech.py", "check.py", "requirements.lock"]:
        shutil.copy2(SOURCE / file, release / file)
    py = release / "venv/bin/python"
    run("uv", "venv", "--python", "3.12", release / "venv")
    run(
        "uv",
        "pip",
        "sync",
        "--only-binary",
        ":all:",
        "--python",
        py,
        release / "requirements.lock",
    )
    for model in MODELS:
        asset(cache, model, release / "models")
    if MAC:
        binary = Path(shutil.which("livekit-server") or "/nonexistent").resolve(
            strict=True
        )
    elif sys.platform == "linux" and platform.machine() == "x86_64":
        asset(cache, LIVEKIT, release / "bin")
        binary = release / "bin/livekit-server"
        binary.chmod(0o700)
    else:
        raise RuntimeError("Unsupported voice host")
    run(binary, "--version")
    run(
        py,
        "-I",
        "-c",
        "import sys;sys.path.insert(0,sys.argv[1]);import check;check.check()",
        release,
        cwd=release,
    )
    shutil.copytree(dist, release / "frontend", ignore=shutil.ignore_patterns("*.map"))
    command = [
        py,
        "-E",
        release / "host.py",
        "--home",
        release,
        "--livekit",
        binary,
        *network_args,
    ]
    start = release / "start"
    start.write_text(
        "#!/bin/sh\numask 077\nexport PATH=/opt/homebrew/bin:/usr/local/bin:/usr/bin:/bin:/Applications/Tailscale.app/Contents/MacOS\nexec "
        + shlex.join(list(map(str, command)))
        + "\n"
    )
    start.chmod(0o700)
    current = root / "current"
    previous = current.resolve(strict=True) if current.is_symlink() else None
    activate(root, release)
    if not args.prepare:
        try:
            launch_agent(root)
            check_desktop(root)
        except Exception:
            if previous:
                activate(root, previous)
                launch_agent(root)
            raise
    print("Nightly → View → Use Custom Frontend →", current / "frontend")
    if previous:
        print("Previous build retained at", previous)
    if url:
        print("Private mobile address", url)
    if args.prepare:
        print("Prepared helper", current / "start")


if __name__ == "__main__":
    main()
