"""The second receptionist (T344, ADR-045), behind `RECEPTIONIST_V2`, off by default.

So far this is the seam only. A turn that carries `SimpleSettings` is v2's, and its loop
is not built: the turn fails closed (`SimpleNotBuilt`, stored as `turn_failed` with
`internal_error`), with no model call and no tool. It is never answered by v1 under a
switch that says v2. Without them a turn is v1's, as before."""

from dataclasses import dataclass

from aibos_api.core.settings import Settings
from aibos_api.modules.llm import Effort


@dataclass(frozen=True)
class SimpleSettings:
    """v2's bounded settings (`RECEPTIONIST_V2_*`), carried by each turn it answers."""

    effort: Effort
    max_calls: int
    max_output_tokens: int


class SimpleNotBuilt(NotImplementedError):
    """A turn asked for v2, which is not built yet."""


def simple_settings(settings: Settings) -> SimpleSettings | None:
    """What a turn claimed now carries: none when the switch is off (v1)."""
    if not settings.receptionist_v2:
        return None
    return SimpleSettings(
        effort=settings.receptionist_v2_effort,
        max_calls=settings.receptionist_v2_max_calls,
        max_output_tokens=settings.receptionist_v2_max_output_tokens,
    )
