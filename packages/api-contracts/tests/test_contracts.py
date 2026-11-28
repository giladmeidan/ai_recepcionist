"""The contract entry point: determinism, hermetic export, drift detection (T012)."""

import json
import os
import socket
import sys
from pathlib import Path
from types import ModuleType
from typing import Any

import pytest
from aibos_api.app import create_app
from aibos_api.core.errors import ErrorCode, ErrorEnvelope
from aibos_api.core.settings import Settings
from fastapi import FastAPI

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


def envelope_app(settings: Settings) -> FastAPI:
    """The real app plus a route that declares the error envelope."""
    app = create_app(settings)

    @app.get("/envelope-probe", responses={422: {"model": ErrorEnvelope}})
    async def envelope_probe() -> dict[str, str]:
        return {"probe": "yes"}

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


def test_generated_files_match_the_committed_ones(
    contracts: ModuleType, tmp_path: Path, committed_copy: Path
) -> None:
    contracts.generate(tmp_path / "fresh")
    assert bytes_of(tmp_path / "fresh") == bytes_of(committed_copy)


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
    contracts.generate(tmp_path, envelope_app)
    schemas = json.loads((tmp_path / SPEC).read_text(encoding="utf-8"))["components"][
        "schemas"
    ]
    assert {"ErrorEnvelope", "ErrorBody"} <= set(schemas)
    assert schemas["ErrorBody"]["properties"]["code"]["$ref"].endswith("/ErrorCode")
    assert sorted(schemas["ErrorCode"]["enum"]) == sorted(c.value for c in ErrorCode)
    assert len(schemas["ErrorCode"]["enum"]) == 5
    assert "ErrorEnvelope" in (tmp_path / TYPES).read_text(encoding="utf-8")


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


def test_p8_a_missing_trailing_newline_is_drift(
    contracts: ModuleType, committed_copy: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    path = committed_copy / SPEC
    path.write_bytes(path.read_bytes().rstrip(b"\n"))
    assert contracts.check(committed_copy) == 1
    printed = out(capsys)
    assert SPEC in printed and DRIFT in printed
    assert not path.read_bytes().endswith(b"\n")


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
