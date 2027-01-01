"""scripts/cloud-setup.sh (T336) prepares a Claude Code cloud machine.

No network and no Docker here: these tests read the script's list of images and compare
it with what the pinned Supabase CLI runs."""

from __future__ import annotations

import json
import os
import re
import subprocess
from pathlib import Path
from typing import Any

REPO_ROOT = Path(__file__).resolve().parents[3]
SCRIPT = REPO_ROOT / "scripts" / "cloud-setup.sh"
CONFIG = REPO_ROOT / "supabase" / "config.jsonc"
CLI_PACKAGE = REPO_ROOT / "node_modules" / "supabase"

# The names in the CLI's own image list (a Dockerfile inside its program): what our
# stack runs beside `pg`, and what it does not, because config.jsonc switches it off or
# because only another command uses it (`differ` and `migra` compare schemas).
OUR_SERVICES = {"kong", "mailpit", "gotrue", "storage"}
NOT_STARTED = {
    *("postgrest", "pgmeta", "studio", "imgproxy", "edgeruntime", "vector"),
    *("supavisor", "realtime", "logflare", "differ", "migra"),
}
OFF = ("api", "realtime", "studio", "edge_runtime", "analytics")


def config() -> dict[str, Any]:
    text = re.sub(r"^\s*//.*$", "", CONFIG.read_text(), flags=re.MULTILINE)
    parsed: dict[str, Any] = json.loads(re.sub(r",(\s*[}\]])", r"\1", text))
    return parsed


def pinned() -> dict[str, str]:
    """The script's list: the name the stack runs, and the source it is pulled from."""
    block = re.search(
        r"^IMAGES='\n(.*?)^'$", SCRIPT.read_text(), re.MULTILINE | re.DOTALL
    )
    assert block, "no IMAGES list in scripts/cloud-setup.sh"
    return dict(line.split(" ") for line in block[1].splitlines())


def cli_list() -> list[tuple[str, str, str]]:
    """The pinned CLI's list: image, tag and service."""
    # pnpm keeps the CLI's program for this computer beside the `supabase` package.
    programs = list(CLI_PACKAGE.resolve().parent.glob("@supabase/cli-*/bin/supabase"))
    assert programs, "the Supabase CLI is not installed; run: make setup"
    found = re.findall(
        rb"FROM ([a-z./-]+):([\w.-]+) AS ([a-z]+)", programs[0].read_bytes()
    )
    return [(image.decode(), tag.decode(), name.decode()) for image, tag, name in found]


def test_every_image_is_pinned_by_a_full_digest() -> None:
    sources = pinned().values()
    assert len(sources) == 5
    for source in sources:
        assert re.fullmatch(r"[a-z-]+(/[a-z-]+)?@sha256:[0-9a-f]{64}", source), source


def test_the_images_are_the_ones_the_pinned_cli_starts() -> None:
    major = config()["db"]["major_version"]
    starts = {
        f"public.ecr.aws/supabase/{image.rsplit('/', 1)[-1]}:{tag}"
        for image, tag, service in cli_list()
        if service in OUR_SERVICES or (service == "pg" and tag.startswith(f"{major}."))
    }
    assert set(pinned()) == starts, (
        "the Supabase CLI wants other images: update IMAGES in scripts/cloud-setup.sh, "
        "each with the digest of the same image on Docker Hub"
    )


def test_the_cli_has_no_service_we_do_not_know() -> None:
    assert {service for _, _, service in cli_list()} == {
        "pg",
        *OUR_SERVICES,
        *NOT_STARTED,
    }, "does `make up` start the new one? Then its image belongs in cloud-setup.sh"


def test_no_other_service_of_the_stack_is_switched_on() -> None:
    stack = config()
    sections = {name: stack[name] for name in OFF}
    sections["db.pooler"] = stack["db"]["pooler"]
    # The CLI leaves this one off when the section is not there, as today.
    sections["storage.image_transformation"] = stack["storage"].get(
        "image_transformation", {"enabled": False}
    )
    on = [name for name, section in sections.items() if section["enabled"] is not False]
    assert on == [], "their images belong in scripts/cloud-setup.sh too"


def test_what_may_wait_for_something_has_a_time_limit() -> None:
    """A setup script that hangs, or takes over 5 minutes, spoils the session."""
    code = re.sub(r"^\s*#.*$", "", SCRIPT.read_text(), flags=re.MULTILINE)
    calls = re.findall(
        r"(\S+ \S+ )?\b(docker (?:info|pull|tag|image|version)|curl -|npm install|"
        r"uv tool|(?:node|pnpm|uv) --version|gitleaks version)",
        code,
    )
    assert len(calls) >= 14
    for before, call in calls:
        assert re.fullmatch(r"\S*limited \d+ ", before), f"no limit on: {call}"


def shell_function(name: str) -> str:
    text = SCRIPT.read_text()
    found = re.search(rf"^{name}\(\) \{{\n.*?^\}}\n", text, re.MULTILINE | re.DOTALL)
    assert found, name
    return found[0]


def pull_images(tmp_path: Path, refused: str) -> tuple[str, str]:
    """The script's `pull_images` with a `docker` that has what it has pulled and cannot
    pull a source that holds `refused`: what it printed, and docker's calls."""
    docker = tmp_path / "docker"
    docker.write_text(
        "#!/bin/sh\n"
        'echo "$*" >>"$LOG"\n'
        'case "$1 $2" in\n'
        '  "image inspect") grep -qx -- "$3" "$LOG.have" ;;\n'
        '  "pull -q") case "$3" in *"$REFUSED"*) exit 1 ;; esac\n'
        '    echo "$3" >>"$LOG.have" ;;\n'
        '  tag*) echo "$3" >>"$LOG.have" ;;\n'
        "esac\n"
    )
    docker.chmod(0o755)
    (tmp_path / "log.have").touch()
    images = re.search(
        r"^IMAGES='\n.*?^'$", SCRIPT.read_text(), re.MULTILINE | re.DOTALL
    )
    assert images
    source = "\n".join(
        [
            images[0],
            f"TMP={tmp_path}\nSTORAGE_IMAGES=scripts/storage-images.txt",
            'limited() { shift; "$@"; }',
            'ok() { echo "ok $2"; }\nbad() { echo "FAIL $2"; }',
            'last_line() { tail -n 1 "$1" 2>/dev/null; }',
            shell_function("pull_images"),
        ]
    )
    done = subprocess.run(
        ["sh", "-c", f"{source}\npull_images"],
        cwd=REPO_ROOT,
        env={
            "PATH": f"{tmp_path}:{os.environ['PATH']}",
            "LOG": str(tmp_path / "log"),
            "REFUSED": refused,
        },
        capture_output=True,
        text=True,
        check=True,
    )
    return done.stdout, (tmp_path / "log").read_text()


def storage_references() -> list[list[str]]:
    lines = (REPO_ROOT / "scripts" / "storage-images.txt").read_text().splitlines()
    return [line.split()[1:] for line in lines if re.match(r"[a-z]", line)]


def test_the_s3_servers_of_the_one_list_are_pulled_too(tmp_path: Path) -> None:
    out, calls = pull_images(tmp_path, "no-such-source")
    (local, _), (second,) = storage_references()
    assert f"pull -q {local}" in calls and f"pull -q {second}" in calls
    assert f"ok {local}" in out and f"ok {second}" in out and "FAIL" not in out
    assert out.count("ok ") == len(pinned()) + len(storage_references())


def test_a_source_that_refuses_is_followed_by_the_next_one(tmp_path: Path) -> None:
    (first, other), (second,) = storage_references()
    out, calls = pull_images(tmp_path, "ghcr.io")
    assert f"pull -q {first}" in calls and f"pull -q {other}" in calls
    assert f"ok {other}" in out and "FAIL" not in out
    (tmp_path / "none").mkdir()
    out, _ = pull_images(tmp_path / "none", "versity")
    assert "FAIL local (S3 server)" in out and f"ok {second}" in out


def test_the_script_refuses_to_run_outside_a_cloud_machine(tmp_path: Path) -> None:
    env = {k: v for k, v in os.environ.items() if k != "CLAUDE_CODE_REMOTE"}
    done = subprocess.run(
        ["sh", str(SCRIPT)],
        env={**env, "HOME": str(tmp_path)},
        capture_output=True,
        text=True,
        check=False,
    )
    assert done.returncode == 1
    # This refusal, not the next one (root on Linux), which has the same exit code.
    assert "not a Claude Code cloud machine; nothing was done" in done.stderr
    assert not list(tmp_path.iterdir())


def test_the_pins_the_script_reads_from_other_files_are_there() -> None:
    """The script takes these with `sed`; a changed line would leave it with nothing."""
    ci = (REPO_ROOT / ".github" / "workflows" / "ci.yml").read_text()
    assert re.search(r"^ *GITLEAKS_VERSION: [\d.]+$", ci, re.MULTILINE)
    assert re.search(r"^ *GITLEAKS_SHA256: [0-9a-f]{64}$", ci, re.MULTILINE)
    package = (REPO_ROOT / "package.json").read_text()
    assert re.search(r'"packageManager": "pnpm@[\d.]+"', package)
    pyproject = (REPO_ROOT / "pyproject.toml").read_text()
    assert re.search(r'^required-version = "==[\d.]+"$', pyproject, re.MULTILINE)
    assert (REPO_ROOT / ".nvmrc").read_text().strip().isdigit()
