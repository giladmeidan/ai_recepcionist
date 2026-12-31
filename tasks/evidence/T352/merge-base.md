# T352 criterion 11: Google and v1 against the merge base

Run 2026-12-31 on a cloud machine, on `50e9b8e` and on the merge base `1d060d4`
(`git archive` of it in a folder of its own, the same `.env`, its own migrations, on the local
stack). No paid call: every model is scripted or replayed. All data is the tests' invented data.

## Method

The same integration files ran once in each tree, each tree's own tests:
`test_` + receptionist_turn, receptionist_booking, receptionist_cassettes, receptionist_routes,
receptionist_simple_{booking,turn,cassettes,whatsapp}, whatsapp_turn, whatsapp_returning_customer,
whatsapp_cassettes, google_booking, booking_tools, simulation_runs, simulation_cassettes.
A pytest plugin (below) recorded, per test, the body of every model request (`build_params`) and
every SQL insert, update and delete with its values.

Masked before comparing: uuids, hashes, event ids, times (by the plugin); the prompt's
today/tomorrow line, `wamid` and `IL.` ids, and the random bytes of the sealed Google token
(`hash`, `nonce`, `ciphertext`) (by the compare script).

## Output

Each tree: `519 passed, 4 skipped`.

```
tests 523 523 same names: True
model requests 1338 1338
sql writes 7427 7427
tests that differ: 1 of which only in order: 1
```

The one test listed as differing holds the same writes in another order (concurrent requests).

## The plugin

```python
"""pytest plugin: per test, every model request body and every SQL write with its values,
ids, times and hashes masked. Used to compare two trees (T352, criterion 11)."""

import json
import os
import re

import pytest
from aibos_api.modules.llm import runner
from aibos_api.modules.llm._claude import build_params
from sqlalchemy import event
from sqlalchemy.engine import Engine

LINES: list[str] = []
_real_run = runner.CallRunner._run


async def _run(self, request, call):
    body = build_params(request, "model")
    LINES.append("request " + json.dumps(body, ensure_ascii=False, default=str, sort_keys=True))
    return await _real_run(self, request, call)


runner.CallRunner._run = _run


@event.listens_for(Engine, "before_cursor_execute")
def _write(conn, cursor, statement, parameters, context, executemany):
    head = statement.lstrip().lower()
    if head.startswith(("insert", "update", "delete", "with")):
        values = parameters
        if isinstance(values, dict):
            values = {k: ("L" if "latency" in k else str(v)) for k, v in values.items()}
        LINES.append("sql " + " ".join(statement.split()) + " " + json.dumps(values, ensure_ascii=False, default=str))


_MASKS = (
    (re.compile(r"[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}"), "ID"),
    (re.compile(r"[0-9a-f]{32,}"), "HASH"),
    (re.compile(r"\b[a-v0-9]{52}\b"), "EVENT"),
    (re.compile(r"\d{4}-\d\d-\d\d[T ]\d\d:\d\d:\d\d(\.\d+)?([+-]\d\d:\d\d|Z)?"), "TIME"),
)


def masked(line: str) -> str:
    for pattern, name in _MASKS:
        line = pattern.sub(name, line)
    return line


@pytest.hookimpl(wrapper=True)
def pytest_runtest_protocol(item, nextitem):
    LINES.clear()
    result = yield
    with open(os.environ["RECORD_TO"], "a") as out:
        out.write(json.dumps([item.nodeid, [masked(x) for x in LINES]], ensure_ascii=False) + "\n")
    return result
```

Run in each tree: `RECORD_TO=out.jsonl PYTHONPATH=<plugin folder>:<tree>/apps/api/src:<tree>/apps/workers/src pytest -p record <files>`.
