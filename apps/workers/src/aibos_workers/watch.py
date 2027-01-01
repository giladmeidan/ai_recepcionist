"""The watch (T381, ADR-050): every serving worker process looks, once a tick, whether
the receptionist is still answering, tells the operator when it is not, and gives a
waiting message its job again.

ONE LOOK writes this process's beat, reads the numbers, and under a lock that one
process holds at a time opens and closes incidents (`decide`, a pure function of the
numbers). One incident per fault, not per customer: 200 customers waiting are one open
row with a count, so one mail when it starts, one when it ends and a reminder in
between. The lock is the transaction's, and the database allows one open row of a kind,
so two watching processes never send the same alert twice.

THE MAILS are sent by a loop of their own (`deliver`), so a slow or dead mail server
never delays a look: what is owed stays owed until it is sent, for a day at most.

A JUST STARTED process does not accuse the other lane until that lane has had the
silence time to come up: after a stop of everything, or a deploy, neither is an alert.

The database is reached through `transaction`, which `worker.py` builds: a handler
module builds no session of its own.
"""

import logging
import time
from collections.abc import Awaitable, Callable, Collection
from contextlib import AbstractAsyncContextManager
from dataclasses import dataclass
from decimal import Decimal
from enum import Enum
from typing import Any

from aibos_api.core import watch_store
from aibos_api.core.alerts import Alert, AlertNotSent, AlertPhase, AlertPort, log_alert
from aibos_api.core.jobs.port import BusinessScope, JobQueuePort
from aibos_api.core.settings import Settings
from aibos_api.core.watch_store import Incident, Numbers
from aibos_api.modules.channels.jobs import (
    WHATSAPP_TURN,
    WhatsappTurnPayload,
    turn_lock_name,
)

logger = logging.getLogger(__name__)

LANES = ("customers", "background")
# How long one database step of the watch may take, pool wait included.
DEADLINE_SECONDS = 20.0
# A mail that is being sent is not sent by another process for this long.
MAIL_LEASE_SECONDS = 300
MAILS_PER_TICK = 20

# One transaction on the worker's login: commits on a normal exit.
Transaction = Callable[[], AbstractAsyncContextManager[Any]]


class State(Enum):
    ACTIVE = "active"  # open one if none is open
    CLEAR = "clear"  # close the open one
    UNKNOWN = "unknown"  # leave it as it is


@dataclass(frozen=True)
class Found:
    incident: Incident
    state: State
    count: int = 1


def _of(kind: str, state: State, count: int = 1) -> Found:
    return Found(Incident(kind, None, None), state, count)


def _lane(
    lane: str, numbers: Numbers, settings: Settings, served: bool, uptime: float
) -> State:
    age = numbers.lanes.get(lane)
    silent = settings.watch_lane_silent_seconds
    if served or (age is not None and age <= silent):
        return State.CLEAR
    return State.UNKNOWN if uptime < silent else State.ACTIVE


def _model(numbers: Numbers, settings: Settings) -> State:
    refused_key = numbers.auth_failures > 0 and not numbers.ok_since_auth_failure
    failing = (
        numbers.model_failures >= settings.watch_model_min_failures
        and numbers.model_failures
        >= settings.watch_model_failure_share * numbers.model_calls
    )
    if refused_key or failing:
        return State.ACTIVE
    if numbers.ok_since_failure or not numbers.recent_failure:
        return State.CLEAR
    return State.UNKNOWN


def _spend(
    numbers: Numbers, settings: Settings, spend: Decimal | None, cap: Decimal
) -> State:
    if spend is None:
        return State.UNKNOWN
    near = cap * Decimal(str(settings.watch_spend_near_share))
    # The gate refuses a call whose reservation would pass the cap, so the sum of what
    # was spent stops a little short of it.
    if (cap > 0 and spend >= cap) or (numbers.cap_refusals > 0 and spend >= near):
        return State.ACTIVE
    return State.CLEAR if spend < near else State.UNKNOWN


def decide(
    numbers: Numbers,
    settings: Settings,
    *,
    served: Collection[str],
    uptime: float,
    spend: Decimal | None,
    cap: Decimal,
    open_incidents: Collection[Incident],
) -> list[Found]:
    """What is wrong now, what is fine, and what cannot be told."""
    found = [
        _of(
            f"{lane}_lane_silent",
            _lane(lane, numbers, settings, lane in served, uptime),
        )
        for lane in LANES
    ]
    waiting = numbers.unanswered
    found.append(
        _of("message_unanswered", State.ACTIVE if waiting else State.CLEAR, waiting)
    )
    found.append(
        _of("model_failing", _model(numbers, settings), numbers.model_failures)
    )
    found.append(
        _of(
            "spend_cap_reached",
            _spend(numbers, settings, spend, cap),
            numbers.cap_refusals,
        )
    )
    failed = numbers.jobs_failed
    found.append(_of("job_failed", State.ACTIVE if failed else State.CLEAR, failed))
    refused = [
        Incident("connection_refused", business, connection)
        for business, connection in numbers.connections
    ]
    found += [Found(incident, State.ACTIVE) for incident in refused]
    listed = {incident.connection_id for incident in refused}
    # A list that was cut says nothing about what is not on it.
    gone = State.UNKNOWN if numbers.connections_cut else State.CLEAR
    found += [
        Found(incident, gone)
        for incident in open_incidents
        if incident.kind == "connection_refused"
        and incident.connection_id not in listed
    ]
    return found


@dataclass(frozen=True)
class _Change:
    alert: Alert
    incident: Incident


def _ids(incident: Incident) -> dict[str, str]:
    if incident.connection_id is None:
        return {}
    return {
        "business_id": str(incident.business_id),
        "connection_id": str(incident.connection_id),
    }


class Watch:
    """One process's watch. `served` are the lanes it serves; `spent` reads the
    platform's model spend of the window; `pick_up` queues a contact's turn again and
    is None where this process does not know that job."""

    def __init__(
        self,
        settings: Settings,
        *,
        served: tuple[str, ...],
        transaction: Transaction,
        spent: Callable[[], Awaitable[Decimal]],
        pick_up: Callable[[watch_store.Waiting], Awaitable[object]] | None,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self._settings = settings
        self._served = served
        self._transaction = transaction
        self._spent = spent
        self._pick_up = pick_up
        self._clock = clock
        self._started = clock()

    async def tick(self) -> None:
        # The beat first, in a transaction of its own: a look that fails later still
        # says this lane is alive.
        async with self._transaction() as session:
            await watch_store.beat(session, self._served)
        for change in await self._look():
            log_alert(change.alert, **_ids(change.incident))
        if self._pick_up is not None:
            await self._pick_up_waiting(self._pick_up)

    async def _read_spend(self) -> tuple[Decimal | None, Decimal]:
        """The window's spend and the cap; None where either cannot be read."""
        try:
            return await self._spent(), self._settings.platform_cap_usd()
        except Exception as error:  # noqa: BLE001 - only the class goes in the log
            logger.warning(f"the spend could not be read ({type(error).__name__})")
            return None, Decimal(0)

    async def _look(self) -> list[_Change]:
        settings = self._settings
        spend, cap = await self._read_spend()
        changes: list[_Change] = []
        async with self._transaction() as session:
            if not await watch_store.look_alone(session):
                return []  # another process is looking now
            numbers = await watch_store.numbers(
                session,
                unanswered_seconds=settings.watch_unanswered_seconds,
                job_failed_seconds=settings.watch_job_failed_window_seconds,
                model_window_seconds=settings.watch_model_window_seconds,
                model_quiet_seconds=settings.watch_model_quiet_seconds,
            )
            open_now = await watch_store.open_incidents(session)
            decided = decide(
                numbers,
                settings,
                served=self._served,
                uptime=self._clock() - self._started,
                spend=spend,
                cap=cap,
                open_incidents=open_now,
            )
            for one in decided:
                incident = one.incident
                if one.state is State.ACTIVE:
                    if await watch_store.open_incident(session, incident, one.count):
                        changes.append(await self._started_now(session, incident, one))
                elif one.state is State.CLEAR and incident in open_now:
                    closed = await watch_store.close_incident(
                        session, incident.kind, incident.connection_id
                    )
                    if closed is not None:
                        changes.append(
                            _Change(
                                Alert(
                                    incident.kind,
                                    AlertPhase.ENDED,
                                    closed.opened_at,
                                    closed.count,
                                ),
                                Incident(
                                    incident.kind,
                                    closed.business_id,
                                    incident.connection_id,
                                ),
                            )
                        )
            for incident, raised in await watch_store.reminders(
                session, settings.watch_reminder_seconds
            ):
                changes.append(
                    _Change(
                        Alert(
                            incident.kind,
                            AlertPhase.REMINDER,
                            raised.opened_at,
                            raised.count,
                        ),
                        incident,
                    )
                )
        return changes

    async def _started_now(
        self, session: Any, incident: Incident, found: Found
    ) -> _Change:
        # The row's own time is this transaction's, as is the database's clock.
        since = await watch_store.now(session)
        return _Change(
            Alert(incident.kind, AlertPhase.STARTED, since, found.count), incident
        )

    async def _pick_up_waiting(
        self, pick_up: Callable[[watch_store.Waiting], Awaitable[object]]
    ) -> None:
        async with self._transaction() as session:
            waiting = await watch_store.pick_up(
                session,
                older_seconds=self._settings.watch_unanswered_seconds,
                max_attempts=self._settings.watch_pickup_max,
                limit=self._settings.watch_pickup_limit_per_tick,
            )
        queued = 0
        for one in waiting:
            try:
                queued += await pick_up(one) is not None
            except Exception as error:  # noqa: BLE001 - one contact stops no other
                logger.warning(
                    f"a waiting message was not queued ({type(error).__name__})"
                )
        if queued:
            logger.info(
                "waiting messages queued again", extra={"fields": {"queued": queued}}
            )


async def queue_turn(
    scope: BusinessScope, queue: JobQueuePort, waiting: watch_store.Waiting
) -> object:
    """Her turn's job, in her business's own job transaction, once while one waits."""
    async with scope(waiting.business_id) as session:
        return await queue.enqueue_once(
            session,
            WHATSAPP_TURN,
            business_id=waiting.business_id,
            payload=WhatsappTurnPayload(
                contact_id=waiting.contact_id, connection_id=waiting.connection_id
            ),
            queueing_lock=turn_lock_name(waiting.contact_id),
        )


async def deliver(transaction: Transaction, alerts: AlertPort) -> None:
    """Send the mails that are owed, oldest first. The first that fails ends the round:
    the server is down, and the rest wait for the next one."""
    async with transaction() as session:
        owed = await watch_store.claim_mail(
            session, lease_seconds=MAIL_LEASE_SECONDS, limit=MAILS_PER_TICK
        )
    down = False
    for mail in owed:
        sent = False
        if not down:
            try:
                await alerts.send(
                    Alert(
                        mail.kind,
                        AlertPhase(mail.phase),
                        mail.opened_at,
                        mail.count,
                        mail.closed_at,
                    )
                )
                sent = True
            except AlertNotSent:
                down = True
        async with transaction() as session:
            await watch_store.mail_done(session, mail.id, mail.phase, sent)
