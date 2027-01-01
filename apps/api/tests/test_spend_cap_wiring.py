"""Each API route builds its business cap from the settings' two numbers (T323, review
R1/Q1/Q3): a non-default cap and window reach the path, so a route that dropped the
window or took the wrong setting fails here and not in production."""

from collections.abc import AsyncIterator, Callable
from contextlib import asynccontextmanager
from decimal import Decimal
from types import SimpleNamespace
from typing import Any
from uuid import uuid4

import pytest
from aibos_api.core.settings import Settings
from aibos_api.modules.llm import SpendCap
from aibos_api.modules.onboarding import preferences
from aibos_api.modules.onboarding import router as setup_router
from aibos_api.modules.receptionist.router import playground_cap
from aibos_api.modules.simulation import router as simulation_router

pytestmark = pytest.mark.anyio

WINDOW = 7200  # not the default (86400)


@pytest.fixture
def odd(make_settings: Callable[..., Settings]) -> Settings:
    return make_settings(
        llm_spend_window_seconds=WINDOW,
        setup_daily_cap_usd=0.31,
        playground_daily_cap_usd=0.32,
        preferences_daily_cap_usd=0.07,
        simulation_daily_cap_usd=0.33,
    )


def request_of(settings: Settings) -> Any:
    return SimpleNamespace(
        app=SimpleNamespace(state=SimpleNamespace(settings=settings))
    )


def test_the_setup_and_playground_caps_are_their_own_settings_and_the_window(
    odd: Settings,
) -> None:
    assert setup_router.setup_cap(odd) == SpendCap(Decimal("0.31"), WINDOW)
    assert playground_cap(odd) == SpendCap(Decimal("0.32"), WINDOW)
    assert setup_router.preferences_cap(odd) == SpendCap(Decimal("0.07"), WINDOW)


def test_the_simulation_routes_take_the_cap_and_the_window_from_the_settings(
    odd: Settings,
) -> None:
    request = request_of(odd)
    assert simulation_router._cap(request) == Decimal("0.33")
    assert simulation_router._window(request) == WINDOW


async def test_the_preferences_press_hands_the_path_its_cap(
    odd: Settings, monkeypatch: pytest.MonkeyPatch
) -> None:
    seen: dict[str, Any] = {}

    @asynccontextmanager
    async def pressing(*_args: object) -> AsyncIterator[None]:
        yield

    async def prepare(*_args: object, **kwargs: Any) -> str:
        seen.update(kwargs)
        return "prepared"

    monkeypatch.setattr(preferences, "pressing", pressing)
    monkeypatch.setattr(preferences, "prepare", prepare)
    request = request_of(odd)
    request.app.state.llm = None
    request.app.state.limits = SimpleNamespace(store=None)  # `pressing` is stubbed
    steps = aiter(
        setup_router.read_suggestion(uuid4(), request, object(), None)  # type: ignore[arg-type]
    )
    assert await anext(steps) == "prepared"  # type: ignore[comparison-overlap]
    assert seen["cap"] == SpendCap(Decimal("0.07"), WINDOW)
