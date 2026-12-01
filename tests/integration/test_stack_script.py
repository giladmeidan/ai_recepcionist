"""The behaviour of `scripts/stack.sh` that keeps the local stack's secrets safe (T020).

Everything here is read-only. The script runs `status` with a scratch HOME and secrets
directory, so it never creates anything and never touches `.env`; the helpers
`mask` and `cli_progress` and `cfg_port` are lifted out of the script and run on
synthetic input. Nothing here needs the stack to be healthy, so this module replaces
the stack-is-up gate of `conftest.py` with a no-op. (`status` itself needs Docker and a
running project, which `make verify` always has; without them the tests fail with the
script's own message.) No real secret is used: every value is generated for the test.
"""

import json
import os
import re
import secrets
import subprocess
import uuid
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parents[2]
SCRIPT = REPO_ROOT / "scripts/stack.sh"
CONFIG = REPO_ROOT / "supabase/config.jsonc"


@pytest.fixture(scope="session", autouse=True)
def stack_is_up() -> None:
    """Replaces the conftest gate: these tests do not need a reachable database."""


def project_id() -> str:
    found = re.search(r'"project_id"\s*:\s*"([^"]+)"', CONFIG.read_text())
    assert found is not None
    return found.group(1)


def load_config() -> dict[str, dict[str, object]]:
    text = re.sub(r"^\s*//.*$", "", CONFIG.read_text(), flags=re.MULTILINE)
    text = re.sub(r",(\s*[}\]])", r"\1", text)
    parsed: dict[str, dict[str, object]] = json.loads(text)
    return parsed


def b64(n: int) -> str:
    return secrets.token_urlsafe(24)[:n]


class SecretSet:
    """A generated, valid per-machine secrets directory under `base`."""

    def __init__(self, base: Path) -> None:
        self.dir = base / "secrets"
        self.dir.mkdir(mode=0o700)
        name = f"stack-{project_id()}"
        self.env = self.dir / f"{name}.env"
        self.jwk = self.dir / f"{name}-signing-keys.json"
        self.values = {
            "AIBOS_STACK_JWT_SECRET": secrets.token_hex(32),
            "AIBOS_STACK_PUBLISHABLE_KEY": f"sb_publishable_{b64(22)}_{b64(8)}",
            "AIBOS_STACK_SECRET_KEY": f"sb_secret_{b64(22)}_{b64(8)}",
            "AIBOS_API_DB_PASSWORD": secrets.token_hex(32),
        }
        self.private = b64(43)
        self.write_env(self.values)
        self.write_jwk({"d": self.private})

    def write_env(self, values: dict[str, str]) -> None:
        self.env.write_text("".join(f"{k}={v}\n" for k, v in values.items()))
        self.env.chmod(0o600)

    def write_jwk(self, extra: dict[str, str]) -> None:
        key = {"kty": "EC", "crv": "P-256", "alg": "ES256", "kid": str(uuid.uuid4())}
        self.jwk.write_text(json.dumps([key | extra]))
        self.jwk.chmod(0o600)

    def every_value(self) -> list[str]:
        return [*self.values.values(), self.private]


def run_status(
    base: Path, directory: Path
) -> tuple[subprocess.CompletedProcess[str], Path]:
    """`sh scripts/stack.sh status` with a scratch HOME, secrets dir and ENV_FILE."""
    home = base / "home"
    home.mkdir(exist_ok=True)
    env_file = base / "env"
    env_file.write_text("KEEP=me\n")
    env = {k: v for k, v in os.environ.items() if not k.startswith("AIBOS_")}
    env["HOME"] = str(home)
    env["DOCKER_CONFIG"] = os.environ.get("DOCKER_CONFIG", str(Path.home() / ".docker"))
    env["AIBOS_SECRETS_DIR"] = str(directory)
    env["ENV_FILE"] = str(env_file)
    result = subprocess.run(
        ["sh", str(SCRIPT), "status"],
        cwd=REPO_ROOT,
        env=env,
        capture_output=True,
        text=True,
        timeout=120,
        check=False,
    )
    return result, env_file


def secrets_line(output: str) -> str:
    lines = [
        line
        for line in output.splitlines()
        if re.match(r"\s*(ok|FAIL)\s+secrets\b", line)
    ]
    assert len(lines) == 1, f"no secrets line (is the stack up? make up):\n{output}"
    return lines[0]


def listing(path: Path) -> list[str]:
    return sorted(str(p.relative_to(path)) for p in path.rglob("*"))


def break_missing_key(s: SecretSet) -> None:
    del s.values["AIBOS_STACK_SECRET_KEY"]
    s.write_env(s.values)


def break_empty_value(s: SecretSet) -> None:
    s.write_env(s.values | {"AIBOS_API_DB_PASSWORD": ""})


def break_malformed_key(s: SecretSet) -> None:
    s.write_env(s.values | {"AIBOS_STACK_PUBLISHABLE_KEY": "sb_publishable_short"})


def break_symlink(s: SecretSet) -> None:
    real = s.dir / "real.env"
    s.env.rename(real)
    s.env.symlink_to(real)


def break_bad_json(s: SecretSet) -> None:
    s.jwk.write_text("not json")


def break_jwk_without_d(s: SecretSet) -> None:
    s.write_jwk({})


def break_symlinked_dir(s: SecretSet) -> None:
    real = s.dir.parent / "real-dir"
    s.dir.rename(real)
    s.dir.symlink_to(real)


DEFECTS = {
    "a key is missing": break_missing_key,
    "a value is empty": break_empty_value,
    "a key is malformed": break_malformed_key,
    "the env file is a symlink": break_symlink,
    "the signing key file is not JSON": break_bad_json,
    "the signing key has no private part": break_jwk_without_d,
    "the secrets directory is a symlink": break_symlinked_dir,
}


@pytest.mark.parametrize("defect", DEFECTS)
def test_status_names_a_defect_in_the_secrets_files(
    tmp_path: Path, defect: str
) -> None:
    s = SecretSet(tmp_path)
    DEFECTS[defect](s)
    before = listing(s.dir)
    result, env_file = run_status(tmp_path, s.dir)
    assert re.match(r"\s*FAIL\s+secrets\b", secrets_line(result.stdout)), result.stdout
    assert result.returncode == 1
    assert listing(s.dir) == before, "status created or removed a file"
    assert env_file.read_text() == "KEEP=me\n"
    assert not any(v in result.stdout + result.stderr for v in s.every_value())


def test_status_accepts_good_secrets_and_only_warns_about_loose_modes(
    tmp_path: Path,
) -> None:
    s = SecretSet(tmp_path)
    result, _ = run_status(tmp_path, s.dir)
    assert re.match(r"\s*ok\s+secrets\b", secrets_line(result.stdout)), result.stdout
    assert "WARN modes" not in result.stdout
    s.env.chmod(0o644)
    loose, _ = run_status(tmp_path, s.dir)
    line = secrets_line(loose.stdout)
    assert re.match(r"\s*ok\s+secrets\b", line)
    assert "WARN modes too loose" in line
    assert s.env.stat().st_mode & 0o777 == 0o644, "status must not change modes"
    assert not any(v in loose.stdout + loose.stderr for v in s.every_value())


def test_status_with_no_secrets_says_what_to_do_and_creates_nothing(
    tmp_path: Path,
) -> None:
    empty = tmp_path / "empty"
    empty.mkdir(mode=0o700)
    result, _ = run_status(tmp_path, empty)
    assert "FAIL" in secrets_line(result.stdout)
    assert "run make up" in secrets_line(result.stdout)
    assert listing(empty) == []
    keys = [
        line for line in result.stdout.splitlines() if re.match(r"\s*FAIL\s+keys", line)
    ]
    assert keys, result.stdout
    assert "make up first" in keys[0], "the keys line must say what to do"


def function_source(*names: str) -> str:
    text = SCRIPT.read_text()
    parts = []
    for name in names:
        found = re.search(
            rf"^{name}\(\) \{{\n.*?^\}}\n", text, flags=re.MULTILINE | re.DOTALL
        )
        assert found is not None, name
        parts.append(found.group(0))
    return "\n".join(parts)


def run_shell(tmp_path: Path, source: str, command: str, stdin: str) -> str:
    return subprocess.run(
        ["sh", "-c", f"{source}\n{command}"],
        env={"PATH": os.environ["PATH"], "TMP": str(tmp_path)},
        input=stdin,
        capture_output=True,
        text=True,
        timeout=30,
        check=True,
    ).stdout


def test_cli_progress_prints_nothing_after_an_ansi_coloured_marker(
    tmp_path: Path,
) -> None:
    s = SecretSet(tmp_path)
    (tmp_path / "mask.sed").write_text(
        "".join(f"s/{v}/.../g\n" for v in s.every_value())
    )
    esc = "\x1b"
    rows = [
        "Starting database...",
        f"{esc}[1;32msupabase{esc}[0m local development setup is running.",
        f"Publishable | {s.values['AIBOS_STACK_PUBLISHABLE_KEY']}",
        f"Password {s.values['AIBOS_API_DB_PASSWORD']}",
        f"d {s.private}",
    ]
    out = run_shell(
        tmp_path,
        function_source("mask", "cli_progress"),
        "cli_progress",
        "\n".join(rows),
    )
    assert out.splitlines() == ["Starting database..."]


def test_mask_replaces_the_per_machine_values_and_the_cli_key_shapes(
    tmp_path: Path,
) -> None:
    s = SecretSet(tmp_path)
    (tmp_path / "mask.sed").write_text(
        "".join(f"s/{v}/.../g\n" for v in s.every_value())
    )
    # Generated: no key-shaped literal is committed (the secret scanner flags it).
    part = b64(20)
    token = f"eyJ{part}.eyJ{b64(20)}.{b64(20)}"
    cli_key = f"sb_secret_{b64(22)}_{b64(8)}"
    text = " ".join([*s.every_value(), token, cli_key])
    out = run_shell(tmp_path, function_source("mask"), "mask", text)
    assert not any(v in out for v in s.every_value())
    assert f"eyJ{part}" not in out
    assert cli_key not in out


def with_api_port(config_text: str, port: int) -> str:
    """The config text with only the `api` section's `port` line set to `port`.

    Fails with its own message when that line is not there to change, so a substitution
    that does nothing cannot pass for a test of the script (T049)."""
    section = re.search(
        r'^  "api":\s*\{.*?^  \},?$', config_text, re.DOTALL | re.MULTILINE
    )
    assert section is not None, "supabase/config.jsonc has no api section"
    changed, count = re.subn(
        r'^(\s*"port"\s*:\s*)\d+',
        rf"\g<1>{port}",
        section.group(0),
        count=1,
        flags=re.MULTILINE,
    )
    assert count == 1, "the api section of the config has no port line to change"
    return config_text.replace(section.group(0), changed, 1)


def unused_port(config_text: str, shipped: int) -> int:
    """The shipped port plus a thousand (or the next free value): no other port in the
    config, so a mix-up between sections shows."""
    taken = {int(n) for n in re.findall(r'"\w*port"\s*:\s*(\d+)', config_text)}
    port = shipped + 1000
    while port in taken:
        port += 1
    return port


def test_ports_are_read_from_the_config(tmp_path: Path) -> None:
    shipped = load_config()
    other = unused_port(CONFIG.read_text(), int(shipped["api"]["port"]))  # type: ignore[call-overload]
    config = tmp_path / "config.jsonc"
    config.write_text(with_api_port(CONFIG.read_text(), other))
    out = run_shell(
        tmp_path,
        f"CONFIG={config}\n" + function_source("cfg_port"),
        "cfg_port api port; cfg_port db port; cfg_port local_smtp port",
        "",
    )
    assert out.split() == [
        str(other),
        str(shipped["db"]["port"]),
        str(shipped["local_smtp"]["port"]),
    ]


def test_a_port_substitution_that_changes_nothing_fails_with_its_own_message() -> None:
    without_port = re.sub(
        r'("api":\s*\{)', r"\1\n    // no port here", CONFIG.read_text(), count=1
    ).replace('"port": ', '"portx": ', 1)  # the api section's own port line
    with pytest.raises(AssertionError, match="api section of the config has no port"):
        with_api_port(without_port, 1234)


def test_the_config_keeps_the_access_surface_closed() -> None:
    config = load_config()
    auth = config["auth"]
    assert config["api"]["enabled"] is False
    assert config["api"]["auto_expose_new_tables"] is False
    assert config["studio"]["enabled"] is False
    assert config["storage"]["s3_protocol"]["enabled"] is False  # type: ignore[index]
    assert auth["minimum_password_length"] == 8
    for key in ("jwt_secret", "publishable_key", "secret_key", "signing_keys_path"):
        assert re.fullmatch(r"env\(AIBOS_STACK_[A-Z_]+\)", str(auth[key])), key


def test_status_prints_one_db_line_and_never_hardens(tmp_path: Path) -> None:
    # The `db` line is the T039 check. `status` only reports it: harden_db is not called
    # from cmd_status, and nothing it prints holds a value.
    s = SecretSet(tmp_path)
    result, _ = run_status(tmp_path, s.dir)
    db_lines = [
        line
        for line in result.stdout.splitlines()
        if re.match(r"\s*(ok|FAIL)\s+db\s", line)
    ]
    assert len(db_lines) == 1, result.stdout
    assert "hardened the database" not in result.stdout
    assert "harden_db" not in function_source("cmd_status")
    assert not any(v in result.stdout + result.stderr for v in s.every_value())


def test_harden_db_sends_only_the_fixed_statements(tmp_path: Path) -> None:
    # `run_to` is replaced by a copy of what harden_db would send to psql on stdin.
    stubs = (
        'run_to() { cp "$RUN_IN" "$TMP/sent"; }\n'
        'fail() { echo "fail: $1"; exit 1; }\nDB_CONTAINER=x\nENV_FILE=.env\n'
    )
    out = run_shell(tmp_path, stubs + function_source("harden_db"), "harden_db", "")
    sent = (tmp_path / "sent").read_text().splitlines()
    revoke = (
        "alter default privileges for role supabase_admin in schema public "
        "revoke all on {} from anon, authenticated, service_role;"
    )
    assert sent == [
        "begin;",
        'alter database postgres reset "app.settings.jwt_secret";',
        *(revoke.format(kind) for kind in ("tables", "sequences", "functions")),
        "commit;",
    ]
    assert out.startswith("  note  hardened the database"), out
    assert "=" not in out
