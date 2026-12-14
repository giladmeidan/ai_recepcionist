"""The edge of the simulation routes that needs no database (T306 step 2): the body of a
start is `text` or `whatsapp` and nothing else (the route answers 422 for any other,
which is what FastAPI makes of this model), and the routes are the four of the brief."""

from collections.abc import Callable

import pytest
from aibos_api.modules.simulation.service import StartRun
from fastapi import FastAPI
from pydantic import ValidationError


@pytest.mark.parametrize("mode", ["text", "whatsapp"])
def test_the_two_modes_are_accepted(mode: str) -> None:
    assert StartRun.model_validate({"mode": mode}).mode == mode


@pytest.mark.parametrize("body", [{"mode": "voice"}, {}, {"mode": "text", "x": 1}])
def test_anything_else_is_refused(body: dict[str, object]) -> None:
    with pytest.raises(ValidationError):
        StartRun.model_validate(body)


def test_the_four_routes_are_there(make_app: Callable[..., FastAPI]) -> None:
    paths = make_app().openapi()["paths"]
    routes = {
        f"{method.upper()} {path}"
        for path, item in paths.items()
        if "/simulation" in path
        for method in item
    }
    base = "/v1/businesses/{business_id}/simulation"
    assert routes == {
        f"GET {base}",
        f"POST {base}/runs",
        f"GET {base}/runs/{{run_id}}",
        f"GET {base}/runs/{{run_id}}/scenarios/{{key}}",
    }
