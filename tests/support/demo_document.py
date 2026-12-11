"""The demo salon "מספרת דנה" as the snapshot document its publish would make, built in
memory (T105 step 3).

The same data file `make demo-salon` publishes
(`packages/domain-schemas/demo-salon.he.json`) is read through that script's own loader,
turned into a Brain with made-up ids and compiled by the real compiler. No database, no
sign-in. The ids are made in a fixed order, 1, 2, 3 ...: the prompt holds a
service's id (the tools take it), so a cassette recorded from this document
replays only if every run makes the same ones.
"""

import datetime
import importlib.util
import sys
import uuid
from pathlib import Path
from types import ModuleType
from typing import Any

from aibos_api.modules.brain import models as m
from aibos_api.modules.brain.models import (
    Brain,
    ConfigurationEntry,
    EmployeeEntry,
    FaqEntry,
    HoursEntry,
    LocationEntry,
    PolicyEntry,
    PreferencesEntry,
    ServiceEntry,
)
from aibos_api.modules.snapshots.compiler import compile_document
from aibos_api.modules.snapshots.document import BusinessFacts, SnapshotDocument
from pydantic import BaseModel

SCRIPT = Path(__file__).resolve().parents[2] / "scripts/demo_salon.py"


def _script() -> ModuleType:
    name = "demo_salon_for_cassettes"
    if name in sys.modules:
        return sys.modules[name]
    spec = importlib.util.spec_from_file_location(name, SCRIPT)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


def demo_document() -> tuple[SnapshotDocument, int]:
    """The compiled document of the demo salon and its `size_chars`."""
    demo: Any = _script().load_demo()
    stamp = datetime.datetime(2026, 12, 1, 9, 0)

    def made(model: type[BaseModel], data: Any, fields: dict[str, Any]) -> Any:
        return model.model_validate({**data.model_dump(), **fields})

    def of(kind: type) -> list[Any]:
        return [e for e in demo.entries if isinstance(e, kind)]

    counter = iter(range(1, 10_000))

    def with_id() -> dict[str, Any]:
        return {
            "id": uuid.UUID(int=next(counter)),
            "source": "owner",
            "updated_at": stamp,
        }

    one = {"source": "owner", "updated_at": stamp}
    brain = Brain(
        business_id=uuid.uuid4(),
        location=made(LocationEntry, of(m.LocationData)[0], one),
        hours=[made(HoursEntry, e, with_id()) for e in of(m.HoursData)],
        services=[made(ServiceEntry, e, with_id()) for e in of(m.ServiceData)],
        employees=[made(EmployeeEntry, e, with_id()) for e in of(m.EmployeeData)],
        policies=[made(PolicyEntry, e, with_id()) for e in of(m.PolicyData)],
        faqs=[made(FaqEntry, e, with_id()) for e in of(m.FaqData)],
        preferences=made(PreferencesEntry, of(m.PreferencesData)[0], one),
        configuration=made(ConfigurationEntry, of(m.ConfigurationData)[0], one),
    )
    facts = BusinessFacts(
        name=demo.business.name,
        category=demo.business.category,
        time_zone=demo.business.time_zone,
    )
    compiled = compile_document(facts, brain)
    return compiled.document, compiled.size_chars
