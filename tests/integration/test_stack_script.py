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
import socket
import subprocess
import urllib.error
import urllib.request
import uuid
from collections.abc import Iterator
from email.message import Message
from pathlib import Path

import pytest

from tests.support.stack import chosen, project_id

REPO_ROOT = Path(__file__).resolve().parents[2]
SCRIPT = REPO_ROOT / "scripts/stack.sh"
CONFIG = REPO_ROOT / "supabase/config.jsonc"


@pytest.fixture(scope="session", autouse=True)
def stack_is_up() -> None:
    """Replaces the conftest gate: these tests do not need a reachable database."""


def script_env() -> dict[str, str]:
    """This process's environment without the stack's own variables, and with the name
    of the stack this checkout uses: a scratch `.env` does not say it (T391)."""
    env = {k: v for k, v in os.environ.items() if not k.startswith("AIBOS_")}
    return env | {"AIBOS_STACK": chosen()}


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
    base: Path, directory: Path, env_text: str = "KEEP=me\n"
) -> tuple[subprocess.CompletedProcess[str], Path]:
    """`sh scripts/stack.sh status` with a scratch HOME, secrets dir and ENV_FILE."""
    home = base / "home"
    home.mkdir(exist_ok=True)
    env_file = base / "env"
    env_file.write_text(env_text)
    env = script_env()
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
    env = script_env()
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


# --- The connection credentials key (T303, ADR-033): its own file, made by `up` ---

CRED_VAR = "CONNECTION_CREDENTIALS_KEY"
CRED_RE = re.compile(r"^k[0-9a-f]{8}:[A-Za-z0-9_-]{43}$")


def cred_value() -> str:
    """A generated, well-formed key: never a committed one."""
    return f"k{secrets.token_hex(4)}:{secrets.token_urlsafe(32)}"


def shell_functions(*names: str) -> str:
    """`function_source`, also for the script's one-line functions."""
    text = SCRIPT.read_text()
    parts = []
    for name in names:
        one_line = re.search(rf"^{name}\(\) \{{ .* \}}$", text, re.MULTILINE)
        parts.append(one_line.group(0) if one_line else function_source(name))
    return "\n".join(parts)


def cred_file(directory: Path) -> Path:
    return directory / f"credentials-{project_id()}.env"


def creds_line(output: str) -> str:
    lines = [
        line
        for line in output.splitlines()
        if re.match(r"\s*(ok|WARN|FAIL)\s+creds\s", line)
    ]
    assert len(lines) == 1, f"no creds line (is the stack up? make up):\n{output}"
    return lines[0]


def test_status_says_ok_when_the_key_file_and_env_agree_and_never_prints_it(
    tmp_path: Path,
) -> None:
    s = SecretSet(tmp_path)
    value = cred_value()
    cred_file(s.dir).write_text(f"{CRED_VAR}={value}\n")
    cred_file(s.dir).chmod(0o600)
    result, env_file = run_status(tmp_path, s.dir, f"KEEP=me\n{CRED_VAR}={value}\n")
    assert re.match(r"\s*ok\s+creds\s", creds_line(result.stdout)), result.stdout
    assert value not in result.stdout + result.stderr
    assert env_file.read_text() == f"KEEP=me\n{CRED_VAR}={value}\n"
    # .env without it (a worktree that has not run `make up` since): a WARN, not a FAIL.
    stale, _ = run_status(tmp_path, s.dir)
    line = creds_line(stale.stdout)
    assert re.match(r"\s*WARN\s+creds\s", line) and "run make up" in line
    assert value not in stale.stdout + stale.stderr


@pytest.mark.parametrize("defect", ["missing", "malformed", "symlink", "empty"])
def test_status_warns_about_a_missing_or_bad_key_file_and_changes_nothing(
    tmp_path: Path, defect: str
) -> None:
    s = SecretSet(tmp_path)
    target = cred_file(s.dir)
    value = cred_value()
    if defect == "malformed":
        target.write_text(f"{CRED_VAR}={value[:-5]}\n")
    elif defect == "empty":
        target.write_text(f"{CRED_VAR}=\n")
    elif defect == "symlink":
        real = tmp_path / "elsewhere.env"
        real.write_text(f"{CRED_VAR}={value}\n")
        target.symlink_to(real)
    before = listing(s.dir)
    result, env_file = run_status(tmp_path, s.dir)
    line = creds_line(result.stdout)
    assert re.match(r"\s*WARN\s+creds\s", line), result.stdout
    assert "run make up" in line
    # The key is a WARN: the T020 secrets line, and the stack, are not failed by it.
    assert re.match(r"\s*ok\s+secrets\b", secrets_line(result.stdout))
    assert listing(s.dir) == before
    assert env_file.read_text() == "KEEP=me\n"
    assert value not in result.stdout + result.stderr
    assert value[:-5] not in result.stdout + result.stderr


def run_ensure_key(directory: Path, tmp_path: Path) -> subprocess.CompletedProcess[str]:
    """`ensure_credentials_key` alone, as `up` runs it once the directory exists."""
    text = SCRIPT.read_text()
    assigns = [
        re.search(rf"^{name}=.*$", text, re.MULTILINE)
        for name in ("SEC_CRED", "CRED_VAR", "CRED_RE")
    ]
    assert all(assigns), "stack.sh does not name the key file, variable and pattern"
    source = "\n".join(
        [
            f"SECRETS_DIR={directory}\nPROJECT_ID={project_id()}\nGEN_TMP=''",
            *[a.group(0) for a in assigns if a],
            'fail() { echo "fail: $1"; exit 1; }',
            shell_functions(
                "rand_hex",
                "rand_key",
                "cred_val",
                "file_mode",
                "credentials_problem",
                "ensure_credentials_key",
            ),
        ]
    )
    return subprocess.run(
        ["sh", "-c", f"{source}\nensure_credentials_key"],
        env={"PATH": os.environ["PATH"]},
        cwd=tmp_path,
        capture_output=True,
        text=True,
        timeout=30,
        check=False,
    )


def test_up_makes_the_key_once_with_mode_600_and_never_rewrites_it(
    tmp_path: Path,
) -> None:
    directory = tmp_path / "secrets"
    directory.mkdir(mode=0o700)
    first = run_ensure_key(directory, tmp_path)
    assert first.returncode == 0, first.stdout + first.stderr
    target = cred_file(directory)
    assert target.stat().st_mode & 0o777 == 0o600
    lines = target.read_text().splitlines()
    assert len(lines) == 1 and lines[0].startswith(f"{CRED_VAR}=")
    value = lines[0].split("=", 1)[1]
    assert CRED_RE.match(value), "not <id>:<43 base64url characters>"
    assert value not in first.stdout + first.stderr
    assert "created" in first.stdout
    # The key opens with the API's own parser: 32 bytes.
    from aibos_api.core.credentials import parse_credentials_key

    assert len(parse_credentials_key(value)[0][1]) == 32
    target.chmod(0o644)
    again = run_ensure_key(directory, tmp_path)
    assert again.returncode == 0, again.stdout
    assert target.read_text() == f"{CRED_VAR}={value}\n", "a second run rewrote it"
    assert target.stat().st_mode & 0o777 == 0o600
    assert "created" not in again.stdout
    assert listing(directory) == [target.name], "a temporary file was left"
    # Another machine (directory) gets another key.
    other = tmp_path / "other"
    other.mkdir(mode=0o700)
    assert run_ensure_key(other, tmp_path).returncode == 0
    assert cred_file(other).read_text() != target.read_text()


def test_up_refuses_a_bad_key_file_and_leaves_it(tmp_path: Path) -> None:
    directory = tmp_path / "secrets"
    directory.mkdir(mode=0o700)
    target = cred_file(directory)
    target.write_text(f"{CRED_VAR}=not-a-key\n")
    result = run_ensure_key(directory, tmp_path)
    assert result.returncode == 1
    assert "malformed" in result.stdout
    assert target.read_text() == f"{CRED_VAR}=not-a-key\n"
    assert "not-a-key" not in result.stdout + result.stderr


def run_write_credentials_env(
    tmp_path: Path, existing: str, value: str
) -> tuple[str, str]:
    """`write_credentials_env` on a scratch .env; returns its text and the output."""
    directory = tmp_path / "secrets"
    directory.mkdir(mode=0o700)
    cred_file(directory).write_text(f"{CRED_VAR}={value}\n")
    env_file = tmp_path / "root.env"
    env_file.write_bytes(existing.encode())
    env_file.chmod(0o600)
    text = SCRIPT.read_text()
    assigns = [
        re.search(rf"^{name}=.*$", text, re.MULTILINE)
        for name in ("SEC_CRED", "CRED_VAR")
    ]
    source = "\n".join(
        [
            f"SECRETS_DIR={directory}\nPROJECT_ID={project_id()}\nGEN_TMP=''",
            f"ENV_FILE={env_file}",
            *[a.group(0) for a in assigns if a],
            'fail() { echo "fail: $1"; exit 1; }',
            shell_functions("cred_val", "put_env_value", "write_credentials_env"),
        ]
    )
    out = subprocess.run(
        ["sh", "-c", f"{source}\nwrite_credentials_env"],
        env={"PATH": os.environ["PATH"]},
        capture_output=True,
        text=True,
        timeout=30,
        check=True,
    ).stdout
    assert env_file.stat().st_mode & 0o777 == 0o600
    assert value not in out, "the key was printed"
    assert listing(tmp_path).count("root.env") == 1
    assert not [p for p in listing(tmp_path) if ".env.put" in p], "a temp file stayed"
    return env_file.read_bytes().decode(), out  # bytes: read_text would fold the CRLF


def test_the_key_is_written_into_env_once_keeping_every_other_line(
    tmp_path: Path,
) -> None:
    value = cred_value()
    text, out = run_write_credentials_env(
        tmp_path,
        f"A=1\r\nexport {CRED_VAR}=old\r\nB=2\n{CRED_VAR}=duplicate\n",
        value,
    )
    assert text == f"A=1\r\nexport {CRED_VAR}={value}\r\nB=2\n"
    assert "written" in out


def test_a_missing_key_line_is_appended_and_a_second_run_changes_nothing(
    tmp_path: Path,
) -> None:
    value = cred_value()
    text, out = run_write_credentials_env(tmp_path, "KEEP=me\n", value)
    assert text == f"KEEP=me\n{CRED_VAR}={value}\n"
    again = tmp_path / "again"
    again.mkdir()
    same, out = run_write_credentials_env(again, text, value)
    assert same == text
    assert "up to date" in out


# --- The worker's login (T043, ADR-044): its own password file, made once ---

WORKER_VAR = "WORKER_DATABASE_URL"
WORKER_PW_VAR = "AIBOS_WORKER_DB_PASSWORD"


def worker_file(directory: Path) -> Path:
    return directory / f"worker-{project_id()}.env"


def worker_line(output: str) -> str:
    lines = [
        line
        for line in output.splitlines()
        if re.match(r"\s*(ok|WARN|FAIL)\s+worker\s", line)
    ]
    assert len(lines) == 1, f"no worker line (is the stack up? make up):\n{output}"
    return lines[0]


def test_status_warns_that_the_worker_login_is_not_made_yet_and_changes_nothing(
    tmp_path: Path,
) -> None:
    s = SecretSet(tmp_path)
    before = listing(s.dir)
    result, env_file = run_status(tmp_path, s.dir)
    line = worker_line(result.stdout)
    assert re.match(r"\s*WARN\s+worker\s", line) and "run make up" in line
    assert re.match(r"\s*ok\s+secrets\b", secrets_line(result.stdout))  # a WARN only
    assert listing(s.dir) == before and env_file.read_text() == "KEEP=me\n"


def test_status_says_ok_when_the_worker_password_and_env_agree_and_never_prints_it(
    tmp_path: Path,
) -> None:
    s = SecretSet(tmp_path)
    password = secrets.token_hex(32)
    worker_file(s.dir).write_text(f"{WORKER_PW_VAR}={password}\n")
    worker_file(s.dir).chmod(0o600)
    url = f"postgresql://aibos_worker:{password}@127.0.0.1:1/postgres"
    result, env_file = run_status(tmp_path, s.dir, f"KEEP=me\n{WORKER_VAR}={url}\n")
    assert re.match(r"\s*ok\s+worker\s", worker_line(result.stdout)), result.stdout
    assert password not in result.stdout + result.stderr
    assert env_file.read_text() == f"KEEP=me\n{WORKER_VAR}={url}\n"
    # The file there, .env without the line (or with another password): a WARN.
    stale, _ = run_status(tmp_path, s.dir)
    assert re.match(r"\s*WARN\s+worker\s", worker_line(stale.stdout))
    assert password not in stale.stdout + stale.stderr


def fake_docker(tmp_path: Path) -> Path:
    """A `docker` that answers the role lookup with $FAKE_ROLE_ROW and records what the
    password command receives on its standard input in $FAKE_STDIN."""
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir(exist_ok=True)
    script = bin_dir / "docker"
    script.write_text(
        "#!/bin/sh\n"
        'case "$*" in\n'
        '  *-tAc*) printf "%s\\n" "$FAKE_ROLE_ROW" ;;\n'
        '  *) cat >"$FAKE_STDIN" ;;\n'
        "esac\n"
    )
    script.chmod(0o755)
    return bin_dir


def run_ensure_worker(
    tmp_path: Path, directory: Path, role_row: str, role: str = "aibos_worker"
) -> subprocess.CompletedProcess[str]:
    """`ensure_worker_role` alone, as `up` runs it, against a fake `docker`."""
    text = SCRIPT.read_text()
    assigns = [
        re.search(rf"^{name}=.*$", text, re.MULTILINE)
        for name in ("SEC_WORKER", "WORKER_PW_VAR", "WORKER_URL_VAR")
    ]
    assert all(assigns)
    source = "\n".join(
        [
            f"SECRETS_DIR={directory}\nPROJECT_ID={project_id()}\nGEN_TMP=''",
            f"TMP={tmp_path}\nENV_FILE=.env\nDB_CONTAINER=fake\nWORKER_ROLE='{role}'",
            *[a.group(0) for a in assigns if a],
            'fail() { echo "fail: $1"; exit 1; }',
            function_source("run_to", "check_worker_role_name", "worker_problem"),
            function_source("ensure_worker_password", "ensure_worker_role"),
            shell_functions("rand_hex", "worker_val", "file_mode"),
        ]
    )
    return subprocess.run(
        ["sh", "-c", f'{source}\nensure_worker_role\necho "present=$WORKER_PRESENT"'],
        env={
            "PATH": f"{fake_docker(tmp_path)}:{os.environ['PATH']}",
            "FAKE_ROLE_ROW": role_row,
            "FAKE_STDIN": str(tmp_path / "psql.stdin"),
        },
        cwd=tmp_path,
        capture_output=True,
        text=True,
        timeout=30,
        check=False,
    )


def test_up_with_the_worker_role_absent_makes_one_note_and_nothing_else(
    tmp_path: Path,
) -> None:
    directory = tmp_path / "secrets"
    directory.mkdir(mode=0o700)
    result = run_ensure_worker(tmp_path, directory, role_row="")
    assert result.returncode == 0, result.stdout + result.stderr
    notes = [line for line in result.stdout.splitlines() if "note" in line]
    assert len(notes) == 1 and "does not exist yet" in notes[0]
    assert "present=\n" in result.stdout + "\n"
    assert listing(directory) == [], "a password file was made for an absent role"
    assert not (tmp_path / "psql.stdin").exists()


def test_up_with_the_worker_role_present_makes_the_password_once_and_sets_it(
    tmp_path: Path,
) -> None:
    directory = tmp_path / "secrets"
    directory.mkdir(mode=0o700)
    first = run_ensure_worker(tmp_path, directory, role_row="f")
    assert first.returncode == 0, first.stdout + first.stderr
    target = worker_file(directory)
    assert target.stat().st_mode & 0o777 == 0o600
    lines = target.read_text().splitlines()
    assert len(lines) == 1 and re.fullmatch(
        rf"{WORKER_PW_VAR}=[0-9a-f]{{64}}", lines[0]
    )
    password = lines[0].split("=", 1)[1]
    assert "present=1" in first.stdout and "created" in first.stdout
    assert password not in first.stdout + first.stderr
    # psql got the password on its standard input, as the \password command: never on a
    # command line, so never in the output either.
    sent = (tmp_path / "psql.stdin").read_text().splitlines()
    assert sent == ["\\password aibos_worker", password, password]
    target.chmod(0o644)
    again = run_ensure_worker(tmp_path, directory, role_row="f")
    assert again.returncode == 0
    assert target.read_text() == f"{WORKER_PW_VAR}={password}\n", (
        "a second run rewrote it"
    )
    assert target.stat().st_mode & 0o777 == 0o600
    assert "created" not in again.stdout and password not in again.stdout
    assert listing(directory) == [target.name], "a temporary file was left"
    # Another machine (directory) gets another password.
    other = tmp_path / "other"
    other.mkdir(mode=0o700)
    run_ensure_worker(tmp_path, other, role_row="f")
    assert worker_file(other).read_text() != target.read_text()


def test_up_refuses_a_worker_role_that_bypasses_rls_and_a_bad_password_file(
    tmp_path: Path,
) -> None:
    directory = tmp_path / "secrets"
    directory.mkdir(mode=0o700)
    bypass = run_ensure_worker(tmp_path, directory, role_row="t")
    assert bypass.returncode == 1 and "bypasses Row-Level Security" in bypass.stdout
    assert listing(directory) == []
    worker_file(directory).write_text(f"{WORKER_PW_VAR}=not-a-password\n")
    bad = run_ensure_worker(tmp_path, directory, role_row="f")
    assert bad.returncode == 1 and "malformed" in bad.stdout
    assert worker_file(directory).read_text() == f"{WORKER_PW_VAR}=not-a-password\n"
    assert "not-a-password" not in bad.stdout + bad.stderr


@pytest.mark.parametrize(
    "role", ["postgres", "aibos_api", "aibos_worker;x", "Aibos_worker"]
)
def test_up_refuses_any_worker_role_name_but_aibos_worker_ones(
    tmp_path: Path, role: str
) -> None:
    directory = tmp_path / "secrets"
    directory.mkdir(mode=0o700)
    result = run_ensure_worker(tmp_path, directory, role_row="f", role=role)
    assert result.returncode == 1 and "is not allowed" in result.stdout, result.stdout
    assert listing(directory) == [] and not (tmp_path / "psql.stdin").exists()


def run_write_worker_env(
    tmp_path: Path, existing: str, present: bool, password: str
) -> tuple[str, str]:
    """`write_worker_env` on a scratch .env; the CLI's DB_URL is a fixed one."""
    env_file = tmp_path / "root.env"
    env_file.write_bytes(existing.encode())
    env_file.chmod(0o600)
    text = SCRIPT.read_text()
    assigns = [
        re.search(rf"^{name}=.*$", text, re.MULTILINE) for name in ("WORKER_URL_VAR",)
    ]
    source = "\n".join(
        [
            f"ENV_FILE={env_file}\nGEN_TMP=''\nWORKER_ROLE=aibos_worker\nWORKER_PW={password}",
            f"WORKER_PRESENT={'1' if present else ''}",
            *[a.group(0) for a in assigns if a],
            'fail() { echo "fail: $1"; exit 1; }',
            "sval() { echo 'postgresql://postgres:postgres@127.0.0.1:54322/db'; }",
            function_source("put_env_value", "write_worker_env"),
        ]
    )
    out = subprocess.run(
        ["sh", "-c", f"{source}\nwrite_worker_env"],
        env={"PATH": os.environ["PATH"]},
        capture_output=True,
        text=True,
        timeout=30,
        check=True,
    ).stdout
    assert password not in out, "the password was printed"
    assert env_file.stat().st_mode & 0o777 == 0o600
    assert not [p for p in listing(tmp_path) if ".env.put" in p], "a temp file stayed"
    return env_file.read_bytes().decode(), out


def test_the_worker_url_is_written_into_env_keeping_every_other_line(
    tmp_path: Path,
) -> None:
    password = secrets.token_hex(32)
    text, out = run_write_worker_env(
        tmp_path, f"A=1\r\nexport {WORKER_VAR}=old\r\nB=2\n", True, password
    )
    url = f"postgresql://aibos_worker:{password}@127.0.0.1:54322/db"
    assert text == f"A=1\r\nexport {WORKER_VAR}={url}\r\nB=2\n"
    assert "written" in out
    again = tmp_path / "again"
    again.mkdir()
    same, out = run_write_worker_env(again, text, True, password)
    assert same == text and "up to date" in out


def test_without_the_role_env_is_left_byte_for_byte_as_it_was(tmp_path: Path) -> None:
    before = f"A=1\n{WORKER_VAR}=postgresql://kept:kept@h:1/d\r\nB=2"
    text, out = run_write_worker_env(tmp_path, before, False, secrets.token_hex(32))
    assert text == before and out == ""


def doctor_worker_line(tmp_path: Path, env_text: str | None) -> str:
    env_file = tmp_path / "doctor.env"
    env_file.unlink(missing_ok=True)
    if env_text is not None:
        env_file.write_text(env_text)
    result = subprocess.run(
        ["sh", str(REPO_ROOT / "scripts/doctor.sh")],
        cwd=REPO_ROOT,
        env={**os.environ, "ENV_FILE": str(env_file)},
        capture_output=True,
        text=True,
        timeout=60,
        check=False,
    )
    lines = [
        line
        for line in result.stdout.splitlines()
        if re.match(r"\s*(ok|note)\s+worker-login\s", line)
    ]
    assert len(lines) == 1, result.stdout
    return lines[0]


def test_doctor_shows_the_worker_login_and_never_its_value(tmp_path: Path) -> None:
    password = secrets.token_hex(8)
    url = f"postgresql://aibos_worker:{password}@127.0.0.1:1/postgres"
    present = doctor_worker_line(tmp_path, f"{WORKER_VAR}={url}\n")
    assert present.strip().startswith("ok") and password not in present
    for text in (None, "KEEP=me\n", f"{WORKER_VAR}=\n"):
        absent = doctor_worker_line(tmp_path, text)
        assert absent.strip().startswith("note") and "run make up" in absent


def test_env_example_has_the_empty_worker_line_and_the_script_writes_that_name() -> (
    None
):
    assert f"{WORKER_VAR}=" in (REPO_ROOT / ".env.example").read_text().splitlines()
    assert f"WORKER_URL_VAR={WORKER_VAR}\n" in SCRIPT.read_text()


# --- The S3 server for documents (T378, scripts/storage.sh) ---------------------------
#
# The rights of the two keys are proved against a server of this test's own (its own
# container, volumes, port and keys), made by the script's own functions.

STORAGE_SCRIPT = REPO_ROOT / "scripts/storage.sh"
STORAGE_KEY_NAMES = [
    f"STORAGE_{who}_KEY_{part}"
    for who in ("ROOT", "UPLOAD", "READ")
    for part in ("ID", "SECRET")
]


def storage_prelude(base: Path, project: str, port: int) -> str:
    """What stack.sh gives scripts/storage.sh, then the script itself."""
    (base / "tmp").mkdir(exist_ok=True)
    (base / "secrets").mkdir(mode=0o700, exist_ok=True)
    return "\n".join(
        [
            f"PROJECT_ID={project}\nSECRETS_DIR={base}/secrets\nTMP={base}/tmp",
            f"ENV_FILE={base}/env\nGEN_TMP=''\nENV_SHOWN=''",
            'fail() { echo "fail: $1"; exit 1; }',
            function_source("run_to", "mask"),
            shell_functions("rand_hex", "file_mode", "put_env_value"),
            f". {STORAGE_SCRIPT}\nSTORAGE_PORT={port}",
        ]
    )


class FileServer:
    def __init__(self, base: Path) -> None:
        self.base = base
        self.project = f"t378test{secrets.token_hex(4)}"
        self.container = f"aibos_storage_{self.project}"
        with socket.socket() as probe:
            probe.bind(("127.0.0.1", 0))
            self.port = probe.getsockname()[1]
        self.url = f"http://127.0.0.1:{self.port}"
        self.keys = base / "secrets" / f"storage-{self.project}.env"

    def run(self, command: str) -> str:
        """The command after the prelude; whatever it prints holds no key."""
        before = self.values()
        done = subprocess.run(
            [
                "sh",
                "-c",
                f"{storage_prelude(self.base, self.project, self.port)}\n{command}",
            ],
            cwd=REPO_ROOT,
            capture_output=True,
            text=True,
            timeout=900,
            check=False,
        )
        assert done.returncode == 0, done.stdout + done.stderr
        printed = done.stdout + done.stderr
        assert not any(v in printed for v in [*before, *self.values()])
        return done.stdout

    def up(self) -> str:
        out = self.run('storage_up; echo "problem=[$STORAGE_PROBLEM]"')
        assert "problem=[]" in out, out
        return out

    def values(self) -> list[str]:
        if not self.keys.is_file():
            return []
        return [
            line.split("=", 1)[1]
            for line in self.keys.read_text().splitlines()
            if "=" in line
        ]

    def status(self, who: str, method: str, name: str) -> str:
        """HTTP status and S3 error code of one signed request for one file."""
        body = '"$TMP/file"' if method == "PUT" else "''"
        return self.run(
            f"""printf hello >"$TMP/file"
            c=$(storage_request {who} {method} /documents/{name} {body})
            echo "$c $(storage_error_code)" """
        ).strip()

    def container_id(self) -> str:
        return subprocess.run(
            ["docker", "inspect", self.container, "--format", "{{.Id}}"],
            capture_output=True,
            text=True,
            check=False,
        ).stdout.strip()

    def remove(self) -> None:
        for command in (
            ["docker", "rm", "-f", self.container],
            ["docker", "volume", "rm", "-f", f"{self.container}_data"],
            ["docker", "volume", "rm", "-f", f"{self.container}_iam"],
        ):
            subprocess.run(command, capture_output=True, check=False)


@pytest.fixture(scope="module")
def file_server(tmp_path_factory: pytest.TempPathFactory) -> Iterator[FileServer]:
    server = FileServer(tmp_path_factory.mktemp("files"))
    try:
        server.up()
        yield server
    finally:
        server.remove()


def http(url: str, method: str = "GET", **headers: str) -> tuple[int, Message]:
    """An unsigned request, never through a proxy."""
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    request = urllib.request.Request(url, method=method, headers=headers)
    try:
        with opener.open(request, timeout=10) as answer:
            return answer.status, answer.headers
    except urllib.error.HTTPError as refused:
        return refused.code, refused.headers


def test_the_upload_key_only_writes_and_the_read_key_only_reads_and_deletes(
    file_server: FileServer,
) -> None:
    file_server.up()
    assert file_server.status("upload", "PUT", "rights/a") == "200"
    assert file_server.status("upload", "GET", "rights/a") == "403 AccessDenied"
    assert file_server.status("upload", "DELETE", "rights/a") == "403 AccessDenied"
    assert file_server.status("read", "PUT", "rights/b") == "403 AccessDenied"
    assert file_server.status("read", "GET", "rights/a") == "200"
    assert file_server.status("read", "DELETE", "rights/a") == "204"
    assert file_server.status("read", "GET", "rights/a") == "404 NoSuchKey"
    # Neither pair lists the bucket or changes who may do what; nobody gets in unsigned.
    for who in ("upload", "read"):
        assert file_server.status(who, "GET", "") == "403 AccessDenied"
        assert file_server.status(who, "GET", "?policy=") == "403 AccessDenied"
    assert http(f"{file_server.url}/documents/rights/a")[0] == 403


def test_the_server_listens_on_loopback_and_logs_no_request(
    file_server: FileServer,
) -> None:
    file_server.up()
    http(f"{file_server.url}/documents/x?X-Amz-Signature=not-a-real-one")
    bindings = subprocess.run(
        ["docker", "port", file_server.container],
        capture_output=True,
        text=True,
        check=True,
    ).stdout.splitlines()
    assert bindings == [f"7070/tcp -> 127.0.0.1:{file_server.port}"]
    logged = subprocess.run(
        ["docker", "logs", file_server.container],
        capture_output=True,
        text=True,
        check=False,
    )
    assert "not-a-real-one" not in logged.stdout + logged.stderr
    assert not any(v in logged.stdout + logged.stderr for v in file_server.values())


@pytest.mark.parametrize(
    ("origin", "allowed"),
    [
        ("http://127.0.0.1:3000", True),
        ("http://localhost:3000", True),
        ("http://localhost:3105", True),
        ("http://example.com", False),
        ("http://127.0.0.1.example.com", False),
        ("http://192.168.1.5:3000", False),
    ],
)
def test_only_an_app_on_this_computer_may_upload_from_a_browser(
    file_server: FileServer, origin: str, allowed: bool
) -> None:
    file_server.up()
    status, headers = http(
        f"{file_server.url}/documents/x",
        "OPTIONS",
        **{
            "Origin": origin,
            "Access-Control-Request-Method": "PUT",
            "Access-Control-Request-Headers": "content-type,if-none-match",
        },
    )
    assert (status == 200) is allowed
    assert headers.get("Access-Control-Allow-Origin") == (origin if allowed else None)


def test_a_second_up_keeps_the_keys_the_files_and_the_container(
    file_server: FileServer,
) -> None:
    file_server.up()
    assert file_server.status("upload", "PUT", "kept/a") == "200"
    assert file_server.keys.stat().st_mode & 0o777 == 0o600
    assert len(file_server.values()) == len(STORAGE_KEY_NAMES)
    keys, container = file_server.keys.read_text(), file_server.container_id()
    file_server.keys.chmod(0o644)
    out = file_server.up()
    assert file_server.keys.stat().st_mode & 0o777 == 0o600
    assert "created" not in out and "started" not in out
    assert file_server.keys.read_text() == keys
    assert file_server.container_id() == container
    assert file_server.status("read", "GET", "kept/a") == "200"
    assert file_server.run("storage_check") == ""


def test_new_keys_replace_the_server_and_the_old_ones_stop_working(
    file_server: FileServer,
) -> None:
    file_server.up()
    assert file_server.status("upload", "PUT", "rotated/a") == "200"
    old, container = file_server.keys.read_text(), file_server.container_id()
    file_server.keys.unlink()
    assert "is missing: run make up" in file_server.run("storage_check")
    file_server.up()
    new = file_server.keys.read_text()
    assert new != old and file_server.container_id() != container
    assert file_server.status("read", "GET", "rotated/a") == "200", "files are kept"
    file_server.keys.write_text(old)
    assert file_server.status("upload", "PUT", "rotated/b") == "403 AccessDenied"
    assert file_server.status("read", "GET", "rotated/a") == "403 AccessDenied"
    assert file_server.status("root", "GET", "rotated/a").startswith("403")
    file_server.keys.write_text(new)


def test_down_removes_the_container_and_keeps_the_files(
    file_server: FileServer,
) -> None:
    file_server.up()
    assert file_server.status("upload", "PUT", "down/a") == "200"
    assert "its files are kept" in file_server.run("storage_down")
    assert file_server.container_id() == ""
    assert "is not running: run make up" in file_server.run("storage_check")
    assert file_server.run("storage_down") == "", "safe to repeat"
    file_server.up()
    assert file_server.status("read", "GET", "down/a") == "200"


def test_a_port_held_by_another_program_is_named(tmp_path: Path) -> None:
    server = FileServer(tmp_path)
    with socket.socket() as holder:
        holder.bind(("127.0.0.1", server.port))
        holder.listen()
        try:
            out = server.run('storage_up; echo "$STORAGE_PROBLEM"')
            assert f"port {server.port} is already in use" in out, out
            assert server.container_id() == "", "a half-made container was left"
        finally:
            server.remove()


def test_the_keys_are_on_no_command_line(tmp_path: Path) -> None:
    """`docker` and `curl` are replaced: one records its arguments and environment, the
    other its arguments and its standard input."""
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    (bin_dir / "docker").write_text(
        f'#!/bin/sh\necho "$*" >>{tmp_path}/argv\nenv >>{tmp_path}/docker.env\n'
    )
    (bin_dir / "curl").write_text(
        f'#!/bin/sh\necho "$*" >>{tmp_path}/argv\n'
        f"cat >>{tmp_path}/curl.stdin\nprintf 200\n"
    )
    for fake in bin_dir.iterdir():
        fake.chmod(0o755)
    server = FileServer(tmp_path)
    out = server.run(
        f"""PATH={bin_dir}:$PATH
        storage_ensure_keys && storage_run some-image && storage_configure
        echo "problem=[$STORAGE_PROBLEM]" """
    )
    assert "problem=[]" in out, out
    argv = (tmp_path / "argv").read_text()
    values = dict(zip(STORAGE_KEY_NAMES, server.values(), strict=True))
    assert "--user" not in argv and "-K -" in argv
    assert "127.0.0.1:" in argv and "--quiet" in argv
    assert not any(v in argv for v in values.values())
    docker_env = (tmp_path / "docker.env").read_text()
    assert values["STORAGE_ROOT_KEY_SECRET"] in docker_env
    assert values["STORAGE_UPLOAD_KEY_SECRET"] not in docker_env
    assert values["STORAGE_ROOT_KEY_SECRET"] in (tmp_path / "curl.stdin").read_text()
    assert not (tmp_path / "tmp" / "storage-user").exists(), "a secret was left"


def test_the_settings_go_into_env_and_the_root_key_does_not(tmp_path: Path) -> None:
    server = FileServer(tmp_path)
    (tmp_path / "env").write_text("KEEP=me\n")
    server.run("storage_ensure_keys; STORAGE_PROBLEM=broken; storage_write_env")
    assert (tmp_path / "env").read_text() == "KEEP=me\n"
    server.run("storage_write_env")
    written = dict(
        line.split("=", 1) for line in (tmp_path / "env").read_text().splitlines()
    )
    keys = dict(zip(STORAGE_KEY_NAMES, server.values(), strict=True))
    assert written == {
        "KEEP": "me",
        "STORAGE_ENDPOINT_URL": server.url,
        "STORAGE_REGION": "us-east-1",
        "STORAGE_BUCKET": "documents",
        **{k: v for k, v in keys.items() if "ROOT" not in k},
    }


@pytest.mark.parametrize(
    ("version", "ok"),
    [("7.85.0", False), ("6.9.9", False), ("7.86.0", True), ("8.5.0", True)],
)
def test_a_curl_too_old_to_sign_is_named(
    tmp_path: Path, version: str, ok: bool
) -> None:
    fake = tmp_path / "bin" / "curl"
    fake.parent.mkdir()
    fake.write_text(f'#!/bin/sh\necho "curl {version} (x86_64-apple-darwin)"\n')
    fake.chmod(0o755)
    server = FileServer(tmp_path)
    out = server.run(f"PATH={fake.parent}:$PATH\nstorage_tools_problem")
    assert (out == "") is ok, out
    if not ok:
        assert "is too old" in out and "7.86 or newer" in out
        assert "problem=[curl" in server.run(
            f'PATH={fake.parent}:$PATH\nstorage_up; echo "problem=[$STORAGE_PROBLEM]"'
        )
        assert not server.keys.exists()


def files_line(output: str) -> str:
    lines = [
        line
        for line in output.splitlines()
        if re.match(r"\s*(ok|FAIL)\s+files\s", line)
    ]
    assert len(lines) == 1, f"no files line (is the stack up? make up):\n{output}"
    return lines[0]


def test_status_reports_a_file_server_it_cannot_use_and_changes_nothing(
    tmp_path: Path,
) -> None:
    s = SecretSet(tmp_path)
    result, _ = run_status(tmp_path, s.dir)
    line = files_line(result.stdout)
    assert "FAIL" in line and "is missing: run make up" in line
    assert "STACK: unhealthy - " in result.stdout and result.returncode == 1
    # Keys the running server does not know.
    keys = s.dir / f"storage-{project_id()}.env"
    values = [secrets.token_hex(16) for _ in STORAGE_KEY_NAMES]
    keys.write_text(
        "".join(f"{k}={v}\n" for k, v in zip(STORAGE_KEY_NAMES, values, strict=True))
    )
    keys.chmod(0o600)
    wrong, env_file = run_status(tmp_path, s.dir)
    assert "the reading key: HTTP 403" in files_line(wrong.stdout), wrong.stdout
    assert env_file.read_text() == "KEEP=me\n"
    assert not any(v in wrong.stdout + wrong.stderr for v in values)


@pytest.mark.parametrize(
    ("unhealthy", "bad", "said"),
    [
        ("", "", "STACK: up"),
        ("", "1", "STACK: unhealthy - files"),
        ("auth", "1", "STACK: unhealthy - auth, files"),
        ("auth", "", "STACK: unhealthy - auth"),
    ],
)
def test_a_broken_file_server_is_unhealthy_but_is_not_a_supabase_failure(
    tmp_path: Path, unhealthy: str, bad: str, said: str
) -> None:
    source = "stopped_containers() { :; }\n" + function_source("final_line")
    done = subprocess.run(
        ["sh", "-c", f"{source}\nfinal_line"],
        env={
            "PATH": os.environ["PATH"],
            "UNHEALTHY": unhealthy,
            "STORAGE_BAD": bad,
        },
        capture_output=True,
        text=True,
        check=False,
    )
    assert done.stdout.splitlines()[0] == said
    assert done.returncode == (0 if said == "STACK: up" else 1)
    # UNHEALTHY decides what `up` does to Supabase: the file server never writes it.
    assert "UNHEALTHY" not in STORAGE_SCRIPT.read_text()


def test_a_bad_storage_key_file_is_reported_and_left_alone(tmp_path: Path) -> None:
    server = FileServer(tmp_path)
    server.keys.parent.mkdir(mode=0o700)
    server.keys.write_text("STORAGE_ROOT_KEY_ID=short-of-the-rest\n")
    out = server.run('storage_up; echo "$STORAGE_PROBLEM"')
    assert "restore it from a backup, or delete it and run make up" in out, out
    assert server.keys.read_text() == "STORAGE_ROOT_KEY_ID=short-of-the-rest\n"
    assert server.container_id() == ""


@pytest.mark.parametrize(
    ("running", "storage_rc", "ended"),
    [
        ("yes", 0, "Stack stopped."),
        ("yes", 1, "Stack did NOT stop cleanly."),
        ("no", 0, "Stack is already stopped."),
        ("no", 1, "Stack did NOT stop cleanly."),
    ],
)
def test_down_stops_the_file_server_and_supabase_whatever_the_other_does(
    tmp_path: Path, running: str, storage_rc: int, ended: str
) -> None:
    """`cmd_down` with everything it calls replaced: nothing real is stopped."""
    source = "\n".join(
        [
            f"TMP={tmp_path}",
            "require_docker() { :; }; require_cli() { :; }; take_lock() { :; }",
            "load_stack_env() { :; }; cli_progress() { cat; }",
            f'storage_down() {{ echo storage >>"$TMP/calls"; return {storage_rc}; }}',
            'sb() { echo supabase >>"$TMP/calls"; : >"$TMP/stopped"; }',
            "project_containers() {",
            f'  [ {running} = no ] || [ -e "$TMP/stopped" ] || echo supabase_db_x',
            "}",
            function_source("cmd_down"),
        ]
    )
    done = subprocess.run(
        ["sh", "-c", f"{source}\ncmd_down"],
        env={"PATH": os.environ["PATH"]},
        capture_output=True,
        text=True,
        timeout=30,
        check=False,
    )
    assert ended in done.stdout, done.stdout + done.stderr
    assert done.returncode == (1 if storage_rc else 0)
    calls = (tmp_path / "calls").read_text().split()
    assert calls == (["storage", "supabase"] if running == "yes" else ["storage"])
