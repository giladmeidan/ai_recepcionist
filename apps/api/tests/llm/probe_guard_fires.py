"""Not collected on its own (no `test_` prefix). `test_llm_guards.py` runs it in a
subprocess and expects it to FAIL at teardown: a test that reaches outside this machine
must fail even when it swallows the error."""

import socket


def test_a_test_that_swallows_the_blocked_lookup() -> None:
    try:
        socket.getaddrinfo("example.com", 80)
    except AssertionError:
        pass  # swallowed, as the SDK does: the guard must still fail the test
