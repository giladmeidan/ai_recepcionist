"""scripts/cloud-setup.sh (T336) prepares a Claude Code cloud machine.

No network and no Docker here: these tests read the script's list of images and compare
it with what the pinned Supabase CLI runs."""

from __future__ import annotations

import os
import re
import subprocess
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[3]
SCRIPT = REPO_ROOT / "scripts" / "cloud-setup.sh"
CONFIG = REPO_ROOT / "supabase" / "config.jsonc"
CLI_PACKAGE = REPO_ROOT / "node_modules" / "supabase"

# The names the CLI's own image list (a Dockerfile inside its program) gives our
# services, and the sections of config.jsonc whose `enabled` would start others.
OUR_SERVICES = {"kong", "mailpit", "gotrue", "storage"}
OFF = ("api", "realtime", "studio", "edge_runtime", "analytics")


def pinned() -> dict[str, str]:
    """The script's list: the name the stack runs, and the source it is pulled from."""
    block = re.search(
        r"^IMAGES='\n(.*?)^'$", SCRIPT.read_text(), re.MULTILINE | re.DOTALL
    )
    assert block, "no IMAGES list in scripts/cloud-setup.sh"
    return dict(line.split(" ") for line in block[1].splitlines())


def cli_images() -> set[str]:
    """What the pinned CLI starts for our services, as it names them."""
    # pnpm keeps the CLI's program for this computer beside the `supabase` package.
    programs = list(CLI_PACKAGE.resolve().parent.glob("@supabase/cli-*/bin/supabase"))
    assert programs, "the Supabase CLI is not installed; run: make setup"
    listed = re.findall(
        rb"FROM ([a-z./-]+):([\w.-]+) AS ([a-z]+)", programs[0].read_bytes()
    )
    major = re.search(r'^\s*"major_version": (\d+)', CONFIG.read_text(), re.MULTILINE)
    assert major
    return {
        f"public.ecr.aws/supabase/{image.decode().rsplit('/', 1)[-1]}:{tag.decode()}"
        for image, tag, service in listed
        if service.decode() in OUR_SERVICES
        or (service == b"pg" and tag.decode().startswith(f"{major[1]}."))
    }


def test_every_image_is_pinned_by_a_full_digest() -> None:
    sources = pinned().values()
    assert len(sources) == 5
    for source in sources:
        assert re.fullmatch(r"[a-z-]+(/[a-z-]+)?@sha256:[0-9a-f]{64}", source), source


def test_the_images_are_the_ones_the_pinned_cli_starts() -> None:
    assert set(pinned()) == cli_images(), (
        "the Supabase CLI wants other images: update IMAGES in scripts/cloud-setup.sh, "
        "each with the digest of the same image on Docker Hub"
    )


def test_no_other_service_of_the_stack_is_switched_on() -> None:
    config = CONFIG.read_text()
    for section in OFF:
        found = re.search(
            rf'^  "{section}": \{{.*?^\s*"enabled": (\w+)',
            config,
            re.MULTILINE | re.DOTALL,
        )
        assert found and found[1] == "false", (
            f"{section} is on: its image belongs in scripts/cloud-setup.sh too"
        )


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
    assert "nothing was done" in done.stderr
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
