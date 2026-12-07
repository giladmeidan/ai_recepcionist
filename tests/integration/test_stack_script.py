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


def run_shell(
    tmp_path: Path,
    source: str,
    command: str,
    stdin: str,
    extra_env: dict[str, str] | None = None,
) -> str:
    return subprocess.run(
        ["sh", "-c", f"{source}\n{command}"],
        env={"PATH": os.environ["PATH"], "TMP": str(tmp_path)} | (extra_env or {}),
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
    without_port = '{\n  "api": {\n    "enabled": false\n  },\n  "db": {"port": 1}\n}\n'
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


# --- Google sign-in (T215): off with its two values absent, on only with both ---

GOOGLE_ID_VAR = "SUPABASE_AUTH_EXTERNAL_GOOGLE_CLIENT_ID"
GOOGLE_SECRET_VAR = "SUPABASE_AUTH_EXTERNAL_GOOGLE_CLIENT_SECRET"
GOOGLE_ENABLED_VAR = "SUPABASE_AUTH_EXTERNAL_GOOGLE_ENABLED"


def google_prelude(env_file: Path) -> str:
    """The script's own Google variables and functions, run against `env_file`."""
    text = SCRIPT.read_text()
    names = ("GOOGLE_ID_VAR", "GOOGLE_SECRET_VAR")
    assigns = [re.search(rf"^{n}=\S+$", text, re.MULTILINE) for n in names]
    assert all(assigns), "stack.sh does not name the two Google variables"
    return "\n".join(
        [
            f"ENV_FILE={env_file}",
            *[a.group(0) for a in assigns if a],
            function_source("env_file_val", "load_google_env", "mask"),
        ]
    )


def load_google(
    tmp_path: Path, env_text: str | None, shell: dict[str, str] | None = None
) -> tuple[list[str], str]:
    """Runs `load_google_env` and prints the three exported variables, then what `mask`
    makes of `secret id` (the values the run saw). Returns (variables, masked text)."""
    env_file = tmp_path / "root.env"
    if env_text is not None:
        env_file.write_text(env_text)
    command = (
        f'load_google_env\nprintf "%s\\n" "${GOOGLE_ID_VAR}" "${GOOGLE_SECRET_VAR}" '
        f'"${GOOGLE_ENABLED_VAR}" "$GOOGLE_ON"\n'
        'printf "%s %s" "$GOOGLE_SECRET" "$GOOGLE_ID" | mask'
    )
    out = run_shell(
        tmp_path, google_prelude(env_file), command, "", extra_env=shell
    ).split("\n")
    return out[:4], "\n".join(out[4:])


def test_the_config_has_google_off_and_reads_the_two_variables() -> None:
    google = load_config()["auth"]["external"]["google"]  # type: ignore[index]
    assert google["enabled"] is False  # `make up` turns it on, never the file
    assert google["client_id"] == f"env({GOOGLE_ID_VAR})"
    assert google["secret"] == f"env({GOOGLE_SECRET_VAR})"
    assert google["skip_nonce_check"] is False
    assert google["redirect_uri"] == ""  # Auth's own callback, the one Google lists
    script = SCRIPT.read_text()
    assert f"GOOGLE_ID_VAR={GOOGLE_ID_VAR}\n" in script
    assert f"GOOGLE_SECRET_VAR={GOOGLE_SECRET_VAR}\n" in script
    example = (REPO_ROOT / ".env.example").read_text().splitlines()
    assert f"{GOOGLE_ID_VAR}=" in example
    assert f"{GOOGLE_SECRET_VAR}=" in example


@pytest.mark.parametrize(
    "env_text",
    [
        None,  # no .env at all (CI, first run)
        "KEEP=me\n",
        f"{GOOGLE_ID_VAR}=\n{GOOGLE_SECRET_VAR}=\n",  # .env.example's lines
        f"{GOOGLE_ID_VAR}=an-id.apps.googleusercontent.com\n",  # only the id
        f"{GOOGLE_SECRET_VAR}=a-secret\n",  # only the secret
        f"{GOOGLE_ID_VAR}=an id\n{GOOGLE_SECRET_VAR}=a-secret\n",  # a space in it
        f"{GOOGLE_ID_VAR}=an-id\n{GOOGLE_SECRET_VAR}=a$ecret\n",  # sed could read $
    ],
    ids=[
        "no-file",
        "other-keys",
        "both-empty",
        "id-only",
        "secret-only",
        "space",
        "dollar",
    ],
)
def test_google_is_off_with_the_values_absent_empty_half_set_or_malformed(
    tmp_path: Path, env_text: str | None
) -> None:
    variables, _ = load_google(tmp_path, env_text)
    # Both variables are always defined: an unset one once broke every CLI call.
    assert variables == ["", "", "false", "false"]


def test_google_is_on_only_with_both_values_and_they_never_survive_mask(
    tmp_path: Path,
) -> None:
    client_id = f"{b64(12)}.apps.googleusercontent.com"
    secret = f"dummy-{b64(20)}"
    text = f'{GOOGLE_ID_VAR}="{client_id}"\nexport {GOOGLE_SECRET_VAR}={secret}\r\n'
    variables, masked = load_google(tmp_path, text)
    assert variables == [client_id, secret, "true", "true"]
    assert secret not in masked and client_id not in masked, masked


def test_the_shell_environment_wins_over_the_env_file_for_google(
    tmp_path: Path,
) -> None:
    text = f"{GOOGLE_ID_VAR}=from-file\n{GOOGLE_SECRET_VAR}=from-file\n"
    shell = {GOOGLE_ID_VAR: "from-shell", GOOGLE_SECRET_VAR: "from-shell"}
    variables, _ = load_google(tmp_path, text, shell)
    assert variables == ["from-shell", "from-shell", "true", "true"]


@pytest.mark.parametrize(
    "lines",
    [
        # `.env.example`'s empty lines copied in, the values added below them
        ["{I}=", "{S}=", "{I}=an-id", "{S}=a-secret"],
        # the values first, the empty lines left below them
        ["{I}=an-id", "{S}=a-secret", "{I}=", '{S}=""'],
        # two real values: the later one
        ["{I}=old-id", "{I}=an-id", "{S}=old-secret", "{S}=a-secret"],
    ],
    ids=["empty-then-value", "value-then-empty", "later-value"],
)
def test_the_last_non_empty_definition_wins_in_the_env_file(
    tmp_path: Path, lines: list[str]
) -> None:
    text = "\n".join(
        line.format(I=GOOGLE_ID_VAR, S=GOOGLE_SECRET_VAR) for line in lines
    )
    variables, _ = load_google(tmp_path, text + "\n")
    assert variables == ["an-id", "a-secret", "true", "true"]


def run_write_cli_env(
    tmp_path: Path, existing: str | None, extra: dict[str, str]
) -> str:
    """`write_cli_env` in a scratch checkout; returns supabase/.env.local's text."""
    (tmp_path / "supabase").mkdir()
    target = tmp_path / "supabase/.env.local"
    if existing is not None:
        target.write_text(existing)
        target.chmod(0o600)
    source = "\n".join(
        [
            f"TMP={tmp_path}\nGEN_TMP=''\nENV_FILE=.env\nSEC_JWK=/keys/signing.json",
            'fail() { echo "fail: $1"; exit 1; }',
            function_source("file_mode", "write_cli_env"),
        ]
    )
    out = subprocess.run(
        ["sh", "-c", f"{source}\ncd {tmp_path}\nwrite_cli_env"],
        env={"PATH": os.environ["PATH"]} | extra,
        capture_output=True,
        text=True,
        timeout=30,
        check=True,
    ).stdout
    assert target.stat().st_mode & 0o777 == 0o600
    assert not any(v in out for v in extra.values() if v), "the values were printed"
    return target.read_text()


def test_the_cli_env_file_carries_google_empty_when_off_and_keeps_other_lines(
    tmp_path: Path,
) -> None:
    text = run_write_cli_env(
        tmp_path,
        "OPENAI_API_KEY=keep-me\n",
        {GOOGLE_ID_VAR: "", GOOGLE_SECRET_VAR: "", GOOGLE_ENABLED_VAR: "false"},
    )
    assert text.splitlines()[0] == "OPENAI_API_KEY=keep-me"
    assert f"{GOOGLE_ID_VAR}=" in text.splitlines()
    assert f"{GOOGLE_SECRET_VAR}=" in text.splitlines()
    assert f"{GOOGLE_ENABLED_VAR}=false" in text.splitlines()


def test_the_cli_env_file_replaces_its_old_google_lines_once(tmp_path: Path) -> None:
    old = (
        f"{GOOGLE_ID_VAR}=old-id\nKEEP=1\n{GOOGLE_ID_VAR}=duplicate\n"
        f"{GOOGLE_ENABLED_VAR}=true\n"
    )
    new = {
        GOOGLE_ID_VAR: "new-id",
        GOOGLE_SECRET_VAR: "new-secret",
        GOOGLE_ENABLED_VAR: "true",
    }
    lines = run_write_cli_env(tmp_path, old, new).splitlines()
    assert lines.count(f"{GOOGLE_ID_VAR}=new-id") == 1
    assert not [line for line in lines if "old-id" in line or "duplicate" in line]
    assert "KEEP=1" in lines
    assert f"{GOOGLE_SECRET_VAR}=new-secret" in lines
    assert f"{GOOGLE_ENABLED_VAR}=true" in lines


def test_status_never_prints_the_google_values(tmp_path: Path) -> None:
    # `status` reads the root .env; the line it prints says on or off, never a value.
    s = SecretSet(tmp_path)
    client_id, secret = f"{b64(12)}.apps.test", f"dummy-{b64(20)}"
    home = tmp_path / "home"
    home.mkdir()
    env_file = tmp_path / "env"
    env_file.write_text(f"{GOOGLE_ID_VAR}={client_id}\n{GOOGLE_SECRET_VAR}={secret}\n")
    env = {k: v for k, v in os.environ.items() if not k.startswith("AIBOS_")}
    env |= {
        "HOME": str(home),
        "AIBOS_SECRETS_DIR": str(s.dir),
        "ENV_FILE": str(env_file),
    }
    env["DOCKER_CONFIG"] = os.environ.get("DOCKER_CONFIG", str(Path.home() / ".docker"))
    result = subprocess.run(
        ["sh", str(SCRIPT), "status"],
        cwd=REPO_ROOT,
        env=env,
        capture_output=True,
        text=True,
        timeout=120,
        check=False,
    )
    assert "supabase local stack" in result.stdout.lower(), result.stdout
    # The `google` health line is there (ok or WARN, as Auth and the file agree).
    line = re.compile(r"^\s+(ok|WARN)\s+google\s", re.MULTILINE)
    assert line.search(result.stdout), result.stdout
    assert client_id not in result.stdout + result.stderr
    assert secret not in result.stdout + result.stderr
