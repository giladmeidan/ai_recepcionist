"""TEMPORARY (T096): shows that a failing stage turns `verify` red. Reverted next."""


def test_this_fails_on_purpose() -> None:
    raise AssertionError("T096: deliberate failure, reverted in the next commit")
