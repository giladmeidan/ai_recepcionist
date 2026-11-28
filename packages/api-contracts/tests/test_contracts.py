"""The contract entry point: determinism, hermetic export, drift detection (T012)."""

import json
import os
import re
import socket
import sys
import warnings
from collections.abc import Callable
from pathlib import Path
from types import ModuleType
from typing import Any

import pytest
from aibos_api.app import create_app
from aibos_api.core.errors import ErrorCode
from aibos_api.core.settings import Settings
from fastapi import APIRouter, FastAPI
from pydantic import BaseModel

SPEC = "openapi.json"
TYPES = "src/schema.ts"
IN_SYNC = "contract-check: in sync (openapi.json, src/schema.ts)"
DRIFT = "Contract drift. Run make contracts and commit the result."


def probe_app(settings: Settings) -> FastAPI:
    """The real app plus one route that is not in the committed contract."""
    app = create_app(settings)

    @app.get("/contract-probe")
    async def contract_probe() -> dict[str, str]:
        return {"probe": "yes"}

    return app


class ProbeBody(BaseModel):
    name: str


def input_probe_app(settings: Settings) -> FastAPI:
    """The real app plus a route with a query parameter and a body: the case where
    FastAPI would add `HTTPValidationError` unless the app declares a default."""
    app = create_app(settings)

    @app.post("/input-probe")
    async def input_probe(limit: int, body: ProbeBody) -> dict[str, str]:
        return {"probe": body.name}

    return app


def _router_with_same_name(prefix: str) -> APIRouter:
    router = APIRouter(prefix=prefix)

    @router.get("/same")
    async def same() -> dict[str, str]:
        return {}

    return router


def duplicate_ids_app(settings: Settings) -> FastAPI:
    """Two included routers whose handlers are both named `same`."""
    app = create_app(settings)
    app.include_router(_router_with_same_name("/a"))
    app.include_router(_router_with_same_name("/b"))
    return app


def two_methods_app(settings: Settings) -> FastAPI:
    """One route with two methods: one handler name, so one ID twice."""
    app = create_app(settings)

    @app.api_route("/both", methods=["GET", "POST"])
    async def both() -> dict[str, str]:
        return {}

    return app


def broken_app(settings: Settings) -> FastAPI:
    raise RuntimeError("factory exploded")


def out(capsys: pytest.CaptureFixture[str]) -> str:
    captured = capsys.readouterr()
    return captured.out + captured.err


def bytes_of(directory: Path) -> dict[str, bytes]:
    return {name: (directory / name).read_bytes() for name in (SPEC, TYPES)}


def test_p1_render_spec_is_deterministic_and_canonical(contracts: ModuleType) -> None:
    first = contracts.render_spec(contracts.build_app())
    second = contracts.render_spec(contracts.build_app())
    assert first == second
    assert first.endswith("}\n") and not first.endswith("\n\n")
    assert (
        first
        == json.dumps(json.loads(first), indent=2, sort_keys=True, ensure_ascii=False)
        + "\n"
    )


def test_p2_generate_embeds_no_output_path_or_time(
    contracts: ModuleType, tmp_path: Path
) -> None:
    contracts.generate(tmp_path / "one" / "deeper")
    contracts.generate(tmp_path / "two")
    assert bytes_of(tmp_path / "one" / "deeper") == bytes_of(tmp_path / "two")
    for content in bytes_of(tmp_path / "two").values():
        assert b"\r" not in content
        assert str(tmp_path).encode() not in content


def test_p3_export_ignores_env_file_and_environment(
    contracts: ModuleType, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    clean = contracts.render_spec(contracts.build_app())

    import aibos_api.core.settings as settings_module

    dotenv = tmp_path / ".env"
    dotenv.write_text("LOG_LEVEL=NOPE\nAPP_ENV=junk\n")
    monkeypatch.setattr(settings_module, "ENV_FILE", dotenv)
    monkeypatch.setenv("APP_ENV", "junk")
    monkeypatch.setenv("LOG_LEVEL", "NOPE")
    monkeypatch.setenv("DATABASE_URL", "junk")
    before = dict(os.environ)

    assert contracts.render_spec(contracts.build_app()) == clean
    assert dict(os.environ) == before


def test_p4_export_opens_no_socket(
    contracts: ModuleType, monkeypatch: pytest.MonkeyPatch
) -> None:
    def refuse(*args: Any, **kwargs: Any) -> None:
        raise AssertionError("the export must not open a connection")

    monkeypatch.setattr(socket.socket, "connect", refuse)
    monkeypatch.setattr(socket, "create_connection", refuse)
    assert '"/health"' in contracts.render_spec(contracts.build_app())


def test_p5_a_changed_api_is_drift_in_both_files(
    contracts: ModuleType, committed_copy: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    before = bytes_of(committed_copy)
    assert contracts.check(committed_copy, probe_app) != 0
    printed = out(capsys)
    assert "openapi.json" in printed and "schema.ts" in printed
    plus_lines = [line for line in printed.splitlines() if line.startswith("+")]
    assert sum("/contract-probe" in line for line in plus_lines) >= 2
    assert DRIFT in printed
    assert "in sync" not in printed
    assert bytes_of(committed_copy) == before


def test_p6_the_error_envelope_is_carried_through(
    contracts: ModuleType, tmp_path: Path
) -> None:
    contracts.generate(tmp_path, input_probe_app)
    spec_text = (tmp_path / SPEC).read_text(encoding="utf-8")
    types_text = (tmp_path / TYPES).read_text(encoding="utf-8")
    schemas = json.loads(spec_text)["components"]["schemas"]
    assert {"ErrorEnvelope", "ErrorBody"} <= set(schemas)
    assert schemas["ErrorBody"]["properties"]["code"]["$ref"].endswith("/ErrorCode")
    assert sorted(schemas["ErrorCode"]["enum"]) == sorted(c.value for c in ErrorCode)
    assert "ErrorEnvelope" in types_text
    assert "HTTPValidationError" not in spec_text + types_text
    assert re.search(r"^\s+input_probe: \{", types_text, re.MULTILINE)
    assert '"operationId": "input_probe"' in spec_text


@pytest.mark.parametrize(
    ("factory", "name", "paths"),
    [
        (duplicate_ids_app, "same", ["GET /a/same", "GET /b/same"]),
        (two_methods_app, "both", ["GET /both", "POST /both"]),
    ],
    ids=["two-routers", "two-methods"],
)
def test_p6_a_duplicate_operation_id_fails_check_and_generate(
    contracts: ModuleType,
    committed_copy: Path,
    capsys: pytest.CaptureFixture[str],
    factory: Callable[[Settings], FastAPI],
    name: str,
    paths: list[str],
) -> None:
    before = bytes_of(committed_copy)
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")  # FastAPI warns about the duplicate itself
        assert contracts.check(committed_copy, factory) == 1
        printed = out(capsys)
        assert "Duplicate operation ID" in printed
        assert f"'{name}'" in printed  # the ID itself, apart from the paths
        assert all(p in printed for p in paths)
        assert "in sync" not in printed
        duplicate = f"Duplicate operation ID .{name}."
        with pytest.raises(contracts.ContractError, match=duplicate):
            contracts.generate(committed_copy, factory)
    assert bytes_of(committed_copy) == before


def test_p7_a_failing_factory_is_a_failure(
    contracts: ModuleType, committed_copy: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    assert contracts.check(committed_copy, broken_app) != 0
    printed = out(capsys)
    assert "factory exploded" in printed
    assert "in sync" not in printed


@pytest.mark.parametrize(
    "generator",
    [
        ["/nonexistent/openapi-typescript"],
        [sys.executable, "-c", "import sys; sys.exit(3)"],
        [sys.executable, "-c", "pass"],  # exits 0 but writes no types file
    ],
    ids=["not-installed", "exits-nonzero", "writes-nothing"],
)
def test_p7_a_failing_generator_is_a_failure(
    contracts: ModuleType,
    committed_copy: Path,
    capsys: pytest.CaptureFixture[str],
    generator: list[str],
) -> None:
    assert contracts.check(committed_copy, generator=generator) != 0
    printed = out(capsys)
    assert "could not generate" in printed
    assert "in sync" not in printed


def tamper_one_byte(path: Path) -> None:
    data = bytearray(path.read_bytes())
    # Flip the case of one letter past the 100th byte: still valid text, other bytes.
    index = next(i for i in range(100, len(data)) if chr(data[i]).isalpha())
    data[index] ^= 0x20
    path.write_bytes(bytes(data))


@pytest.mark.parametrize("name", [SPEC, TYPES])
def test_p8_a_one_byte_change_is_drift(
    contracts: ModuleType,
    committed_copy: Path,
    capsys: pytest.CaptureFixture[str],
    name: str,
) -> None:
    tamper_one_byte(committed_copy / name)
    tampered = bytes_of(committed_copy)
    assert contracts.check(committed_copy) == 1
    printed = out(capsys)
    assert name in printed and DRIFT in printed
    other = TYPES if name == SPEC else SPEC
    assert f"--- {committed_copy / other}" not in printed
    assert "in sync" not in printed
    assert bytes_of(committed_copy) == tampered


@pytest.mark.parametrize("name", [SPEC, TYPES])
def test_p8_a_missing_trailing_newline_is_drift(
    contracts: ModuleType,
    committed_copy: Path,
    capsys: pytest.CaptureFixture[str],
    name: str,
) -> None:
    path = committed_copy / name
    path.write_bytes(path.read_bytes().rstrip(b"\n"))
    tampered = bytes_of(committed_copy)
    assert contracts.check(committed_copy) == 1
    printed = out(capsys)
    assert name in printed and DRIFT in printed
    assert bytes_of(committed_copy) == tampered


@pytest.mark.parametrize("name", [SPEC, TYPES])
def test_p8_crlf_line_endings_are_drift(
    contracts: ModuleType,
    committed_copy: Path,
    capsys: pytest.CaptureFixture[str],
    name: str,
) -> None:
    path = committed_copy / name
    path.write_bytes(path.read_bytes().replace(b"\n", b"\r\n"))
    tampered = bytes_of(committed_copy)
    assert contracts.check(committed_copy) == 1
    printed = out(capsys)
    assert name in printed and DRIFT in printed
    assert "in sync" not in printed
    assert bytes_of(committed_copy) == tampered


def test_p8_a_deleted_file_is_reported_missing(
    contracts: ModuleType, committed_copy: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    (committed_copy / TYPES).unlink()
    assert contracts.check(committed_copy) == 1
    printed = out(capsys)
    assert f"missing: {committed_copy / TYPES}" in printed
    assert DRIFT in printed
    assert not (committed_copy / TYPES).exists()


def test_p9_a_fresh_generation_is_in_sync(
    contracts: ModuleType, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    contracts.generate(tmp_path)
    before = bytes_of(tmp_path)
    assert contracts.check(tmp_path) == 0
    assert IN_SYNC in out(capsys)
    assert bytes_of(tmp_path) == before


# --- the fixed environment (Q2, R4) and the generator's environment (Q4) -------------


def test_the_placeholder_database_url_is_what_the_factory_and_openapi_see(
    contracts: ModuleType, monkeypatch: pytest.MonkeyPatch
) -> None:
    seen: list[dict[str, str]] = []
    original = FastAPI.openapi

    def recording_openapi(self: FastAPI) -> dict[str, Any]:
        seen.append(dict(os.environ))
        return original(self)

    def recording_factory(settings: Settings) -> FastAPI:
        seen.append(dict(os.environ))
        return create_app(settings)

    monkeypatch.setattr(FastAPI, "openapi", recording_openapi)
    monkeypatch.setenv("APP_ENV", "junk")
    before = dict(os.environ)

    contracts.render_spec(contracts.build_app(recording_factory))

    assert seen == [contracts.EXPORT_ENV, contracts.EXPORT_ENV]
    assert contracts.EXPORT_ENV["DATABASE_URL"].startswith("postgresql://")
    assert "@" in contracts.EXPORT_ENV["DATABASE_URL"]
    assert ":" not in contracts.EXPORT_ENV["DATABASE_URL"].split("@")[0].split("//")[1]
    assert dict(os.environ) == before


def test_the_environment_is_restored_when_the_factory_raises(
    contracts: ModuleType, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("APP_ENV", "junk")
    before = dict(os.environ)
    with pytest.raises(RuntimeError, match="factory exploded"):
        contracts.build_app(broken_app)
    assert dict(os.environ) == before


def test_the_generator_gets_a_minimal_environment(
    contracts: ModuleType,
    committed_copy: Path,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    recorded = tmp_path / "generator-env.json"
    script = (
        "import json, os, sys\n"
        f"json.dump(sorted(os.environ), open({str(recorded)!r}, 'w'))\n"
        "open(sys.argv[3], 'w').write('types')\n"
    )
    monkeypatch.setenv("NODE_OPTIONS", "--no-such-flag")
    monkeypatch.setenv("npm_config_registry", "http://127.0.0.1:1")
    monkeypatch.setenv("FORCE_COLOR", "1")
    contracts.generate(tmp_path / "out", generator=[sys.executable, "-c", script])
    names = set(json.loads(recorded.read_text()))
    assert "PATH" in names
    assert not {"NODE_OPTIONS", "npm_config_registry", "FORCE_COLOR"} & names


def test_a_hostile_node_environment_does_not_change_the_output(
    contracts: ModuleType,
    baseline: Path,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("NODE_OPTIONS", "--no-such-flag")
    monkeypatch.setenv("npm_config_registry", "http://127.0.0.1:1")
    contracts.generate(tmp_path)
    assert bytes_of(tmp_path) == bytes_of(baseline)


# --- generate is all or nothing (R2) -------------------------------------------------

FAILING_GENERATORS = [
    ["/nonexistent/openapi-typescript"],
    [sys.executable, "-c", "import sys; sys.exit(3)"],
    [sys.executable, "-c", "pass"],
]


@pytest.mark.parametrize("generator", FAILING_GENERATORS)
def test_r2_a_failing_generator_leaves_the_files_untouched(
    contracts: ModuleType, committed_copy: Path, generator: list[str]
) -> None:
    before = bytes_of(committed_copy)
    with pytest.raises(contracts.ContractError):
        contracts.generate(committed_copy, probe_app, generator)
    assert bytes_of(committed_copy) == before


def test_r2_a_failing_factory_leaves_the_files_untouched(
    contracts: ModuleType, committed_copy: Path
) -> None:
    before = bytes_of(committed_copy)
    with pytest.raises(RuntimeError, match="factory exploded"):
        contracts.generate(committed_copy, broken_app)
    assert bytes_of(committed_copy) == before


def test_r2_a_failed_generate_creates_nothing(
    contracts: ModuleType, tmp_path: Path
) -> None:
    target = tmp_path / "never-written"
    with pytest.raises(contracts.ContractError):
        contracts.generate(target, generator=["/nonexistent/openapi-typescript"])
    assert not target.exists()


def test_the_generator_failure_says_how_to_recover(
    contracts: ModuleType, tmp_path: Path
) -> None:
    with pytest.raises(contracts.ContractError, match="make setup"):
        contracts.generate(tmp_path, generator=["/nonexistent/openapi-typescript"])


# --- the command line (Q1) -----------------------------------------------------------


@pytest.fixture
def package_dir(
    contracts: ModuleType, committed_copy: Path, monkeypatch: pytest.MonkeyPatch
) -> Path:
    """`main` works on `contracts.PACKAGE_DIR`; point it at the temporary copy.

    The command line has no option for this, so the tests patch the module constant.
    """
    monkeypatch.setattr(contracts, "PACKAGE_DIR", committed_copy)
    return committed_copy


def without_pnpm(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("PATH", "/usr/bin:/bin")


def test_q1_main_check_is_zero_when_in_sync(
    contracts: ModuleType, package_dir: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    before = bytes_of(package_dir)
    assert contracts.main(["check"]) == 0
    assert IN_SYNC in out(capsys)
    assert bytes_of(package_dir) == before


@pytest.mark.parametrize("name", [SPEC, TYPES])
def test_q1_main_check_is_non_zero_on_drift(
    contracts: ModuleType,
    package_dir: Path,
    capsys: pytest.CaptureFixture[str],
    name: str,
) -> None:
    tamper_one_byte(package_dir / name)
    tampered = bytes_of(package_dir)
    assert contracts.main(["check"]) != 0
    printed = out(capsys)
    assert name in printed and DRIFT in printed and "in sync" not in printed
    assert bytes_of(package_dir) == tampered


def test_q1_main_check_is_non_zero_when_generation_fails(
    contracts: ModuleType,
    package_dir: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    before = bytes_of(package_dir)
    without_pnpm(monkeypatch)
    assert contracts.main(["check"]) != 0
    printed = out(capsys)
    assert "pnpm" in printed and "in sync" not in printed
    assert bytes_of(package_dir) == before


def test_q1_main_generate_writes_exactly_the_two_files_in_the_package(
    contracts: ModuleType,
    package_dir: Path,
    baseline: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    for name in (SPEC, TYPES):
        (package_dir / name).write_text("stale\n")
    assert contracts.main(["generate"]) == 0
    assert bytes_of(package_dir) == bytes_of(baseline)
    written = {p.relative_to(package_dir).as_posix() for p in package_dir.rglob("*")}
    assert written == {SPEC, "src", TYPES}
    assert "wrote" in out(capsys)


def test_q1_main_generate_into_an_empty_package(
    contracts: ModuleType, package_dir: Path, baseline: Path
) -> None:
    for name in (SPEC, TYPES):
        (package_dir / name).unlink()
    assert contracts.main(["generate"]) == 0
    assert bytes_of(package_dir) == bytes_of(baseline)


def test_q1_main_generate_failure_is_non_zero_and_changes_nothing(
    contracts: ModuleType,
    package_dir: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    tamper_one_byte(package_dir / SPEC)
    before = bytes_of(package_dir)
    without_pnpm(monkeypatch)
    assert contracts.main(["generate"]) != 0
    assert "could not generate" in out(capsys)
    assert bytes_of(package_dir) == before


@pytest.mark.parametrize(
    "argv", [[], ["bogus"], ["check", "--dir", "/tmp"], ["generate", "--out", "/tmp"]]
)
def test_q1_the_command_line_has_no_way_to_swap_the_directory_or_factory(
    contracts: ModuleType, argv: list[str]
) -> None:
    with pytest.raises(SystemExit) as stopped:
        contracts.main(argv)
    assert stopped.value.code == 2
