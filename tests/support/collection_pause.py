"""Keeps Python's own memory clean-up out of a measured stretch of a test (T389).

Late in `make test` the process holds about a million objects, and one full collection
stops everything for 0.6 s on a fast machine and a second on CI. Landing inside a test
that measures a second or less, it is not what that test is about. The limits stay.
"""

import gc
from collections.abc import Iterator
from contextlib import contextmanager


@contextmanager
def no_collection_pause() -> Iterator[None]:
    was_on = gc.isenabled()
    gc.disable()
    try:
        yield
    finally:
        if was_on:
            gc.enable()
