"""Live mode and the tunnel for the owner's own WhatsApp number (T318 step 6).

    make start-live       # `check`, then the API, webhook listener, worker and web app
    make whatsapp-tunnel  # `tunnel`: cloudflared to the listener, prints the URL

Never part of `make verify`. Nothing here calls the internet; only the `cloudflared` it
starts does, when you run the tunnel yourself. Nothing here prints a value of `.env`: a
message names the variable and what is wrong with it.

`check` is what keeps the two modes apart. The worker builds a Graph adapter whether or
not `WHATSAPP_SIM` is set, so the way to be sure a live run cannot be mistaken for the
simulator (or the simulator's committed test secrets for Meta's) is to refuse to start
when the settings say either: the simulator flag on, the fake Graph on, a value missing,
or the app secret or the verify token being the local test value `make start` uses. The
environment of the shell wins over `.env`, as it does for the API.

`tunnel` runs a TryCloudflare quick tunnel (no account) to the webhook listener's port,
which answers only the webhook (`aibos_api/core/webhook_only.py`), and prints the
callback URL. The address is random each run and lives only while this runs.
"""

from __future__ import annotations

import argparse
import os
import re
import shutil
import socket
import subprocess
import sys
from collections.abc import Callable, Mapping, Sequence
from pathlib import Path

from aibos_api.core.settings import LOCAL_TEST_APP_SECRET, LOCAL_TEST_VERIFY_TOKEN
from aibos_api.core.webhook_only import WHATSAPP_WEBHOOK_PATH
from dotenv import dotenv_values

ROOT = Path(__file__).resolve().parents[1]
LISTENER_PORT = 8011

# Variables whose absence stops a live run, and what each is for.
NEEDED = {
    "WHATSAPP_APP_SECRET": "Meta's app secret (App settings > Basic)",
    "WHATSAPP_VERIFY_TOKEN": "a verify token you made, the same one you give Meta",
    "CONNECTION_CREDENTIALS_KEY": "the key that seals tokens (make up writes it)",
    "ANTHROPIC_API_KEY": "the model's key",
    # T043: the worker and the webhook listener log in as `aibos_worker`; without it
    # neither starts (make up writes it once the worker role exists).
    "WORKER_DATABASE_URL": "the worker's database login (make up writes it)",
}
FLAGS_OFF = {
    "WHATSAPP_SIM": "the simulator sends her replies to its own window, not to Meta",
    "WHATSAPP_GRAPH_FAKE": "the fake Graph sends nothing to Meta",
}
_FALSE = {"", "0", "false", "f", "no", "n", "off"}
TEST_VALUES = {
    "WHATSAPP_APP_SECRET": LOCAL_TEST_APP_SECRET,
    "WHATSAPP_VERIFY_TOKEN": LOCAL_TEST_VERIFY_TOKEN,
}


def read_values(env_file: Path | None = None) -> dict[str, str]:
    """`.env` with the shell's environment on top of it (the API reads them in this
    order). Values stay in this dictionary; no message below prints one."""
    file = ROOT / ".env" if env_file is None else env_file
    values = {k: v for k, v in dotenv_values(file).items() if v is not None}
    values.update(os.environ)
    return values


def problems(values: Mapping[str, str]) -> list[str]:
    """What stops a live start, one sentence each, naming variables and never values."""
    found: list[str] = []
    for name, why in FLAGS_OFF.items():
        if values.get(name, "").strip().lower() not in _FALSE:
            found.append(f"{name} is on, and live mode needs it off: {why}.")
    for name, what in NEEDED.items():
        if not values.get(name, "").strip():
            found.append(f"{name} is missing in .env: {what}.")
    for name, test_value in TEST_VALUES.items():
        if values.get(name, "") == test_value:
            found.append(
                f"{name} is the local test value `make start` uses; put Meta's real "
                "one in .env (the runbook says where to get it)."
            )
    return found


def check(env_file: Path | None = None) -> int:
    found = problems(read_values(env_file))
    if not found:
        print("start-live: the settings are fit for the real number.")
        return 0
    print("start-live: not starting, because:", file=sys.stderr)
    for line in found:
        print(f"  - {line}", file=sys.stderr)
    print(
        "Nothing was started. Guide: docs/runbooks/whatsapp-phone.md", file=sys.stderr
    )
    return 1


# --- the tunnel ---

_TUNNEL_URL = re.compile(r"https://[a-z0-9-]+\.trycloudflare\.com")
_ERROR_LINE = re.compile(r"\bERR\b")


def tunnel_command(cloudflared: str, port: int) -> list[str]:
    return [cloudflared, "tunnel", "--url", f"http://127.0.0.1:{port}"]


def callback_url(line: str) -> str | None:
    """The callback address for a line of cloudflared's output, or None."""
    found = _TUNNEL_URL.search(line)
    return None if found is None else found.group(0) + WHATSAPP_WEBHOOK_PATH


def is_listening(port: int) -> bool:
    try:
        with socket.create_connection(("127.0.0.1", port), timeout=1):
            return True
    except OSError:
        return False


def tunnel(
    port: int,
    *,
    dry_run: bool = False,
    which: Callable[[str], str | None] = shutil.which,
    listening: Callable[[int], bool] = is_listening,
    spawn: Callable[[list[str]], subprocess.Popen[str]] | None = None,
) -> int:
    path = which("cloudflared")
    if path is None:
        print(
            "whatsapp-tunnel: cloudflared is not installed (macOS: brew install "
            "cloudflared). Nothing was started.",
            file=sys.stderr,
        )
        return 1
    command = tunnel_command(path, port)
    if dry_run:
        print("whatsapp-tunnel (dry run, nothing started):", " ".join(command))
        print(
            f"The callback URL would be https://<random>.trycloudflare.com{WHATSAPP_WEBHOOK_PATH}"
        )
        return 0
    if not listening(port):
        print(
            f"whatsapp-tunnel: nothing listens on 127.0.0.1:{port}. Start the app "
            "first, in another terminal:  make start-live",
            file=sys.stderr,
        )
        return 1
    start = spawn or (
        lambda cmd: subprocess.Popen(
            cmd,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
        )
    )
    process = start(command)
    shown = False
    try:
        assert process.stdout is not None
        for line in process.stdout:
            url = callback_url(line)
            if url is not None and not shown:
                shown = True
                print(
                    "\nwhatsapp-tunnel: paste this as the Callback URL in Meta's "
                    f"dashboard (WhatsApp > Configuration):\n\n  {url}\n\n"
                    "The verify token is WHATSAPP_VERIFY_TOKEN from .env (not printed "
                    "here). The address lives only while this runs; Ctrl-C closes "
                    "it.\n",
                    flush=True,
                )
            elif _ERROR_LINE.search(line):
                print(line.rstrip(), file=sys.stderr, flush=True)
    except KeyboardInterrupt:
        pass
    finally:
        if process.poll() is None:
            process.terminate()
            try:
                process.wait(timeout=5)
            except subprocess.TimeoutExpired:
                process.kill()
    if not shown:
        print(
            "whatsapp-tunnel: cloudflared ended before it gave an address.",
            file=sys.stderr,
        )
        return 1
    return 0


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    sub = parser.add_subparsers(dest="command", required=True)
    sub.add_parser("check", help="refuse a live start whose settings are wrong")
    run = sub.add_parser("tunnel", help="cloudflared to the webhook listener")
    run.add_argument("--port", type=int, default=LISTENER_PORT)
    run.add_argument(
        "--dry-run", action="store_true", help="print the command, start nothing"
    )
    args = parser.parse_args(argv)
    if args.command == "check":
        return check()
    return tunnel(args.port, dry_run=args.dry_run)


if __name__ == "__main__":
    sys.exit(main())
