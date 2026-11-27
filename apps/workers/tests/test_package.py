import aibos_api
import aibos_workers


def test_workers_package_exposes_version() -> None:
    assert aibos_workers.__version__ == "0.0.0"


def test_workers_can_import_api() -> None:
    # Proves the uv workspace dependency aibos-workers -> aibos-api (ADR-001).
    assert aibos_api.__version__
