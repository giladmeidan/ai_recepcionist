"""The setup agent's states (product plan 8.1) and which moves code allows. Pure.

`created -> sources -> discovery -> review -> ready`, lower case, the strings of the
catalog's `AskedIn` and of `onboarding_sessions.state` (T223: the setup starts with the
owner's website and files, and how the receptionist speaks is set on the settings
screen, not in a step). `created` is the state of a business with no session; starting
the setup is the move to `FIRST`, so `created` is never stored and never a target.

The owner moves with "next" and "back" (T203 decision 7): one step forward, or any step
back. Staying where it is, jumping ahead and going back to `created` are refused. The
model never moves the state.
"""

from enum import StrEnum

from aibos_api.modules.brain.catalog import AskedIn


class OnboardingState(StrEnum):
    CREATED = "created"
    SOURCES = "sources"
    DISCOVERY = "discovery"
    REVIEW = "review"
    READY = "ready"


ORDER = tuple(OnboardingState)
FIRST = OnboardingState.SOURCES

# The catalog names where a requirement is filled: the states that ask questions, and
# `settings`, which is a screen and no state.
assert {a.value for a in AskedIn} - {AskedIn.SETTINGS.value} <= {
    s.value for s in OnboardingState
}


def may_move(current: OnboardingState, target: OnboardingState) -> bool:
    """One step forward, or any step back that stays in a started session."""
    if OnboardingState.CREATED in (current, target):
        return False
    here, there = ORDER.index(current), ORDER.index(target)
    return there == here + 1 or there < here
