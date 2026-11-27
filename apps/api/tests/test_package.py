import aibos_api


def test_package_exposes_version() -> None:
    assert aibos_api.__version__ == "0.0.0"
