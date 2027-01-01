"""Salons, customers and aged WhatsApp rows for the watch's tests (T381), written as
`postgres` into a throwaway database. Nothing waits for time to pass: a row says how old
it is."""

import json
import uuid
from dataclasses import dataclass
from typing import Any

from tests.support.throwaway_db import psql

# Values that must never reach an alert, a log line, a row of the watch or the health
# address (criterion 10).
PLANTED_NAME = "Rina-Planted-Name"
PLANTED_PHONE = "+972509999123"
PLANTED_TEXT = "planted-message-text-secret"
PLANTED_SK = "sk-planted-value"
PLANTED = (PLANTED_NAME, PLANTED_PHONE, PLANTED_TEXT, PLANTED_SK)


@dataclass(frozen=True)
class Salon:
    business: uuid.UUID
    connection: uuid.UUID
    snapshot: uuid.UUID | None


@dataclass
class World:
    database: str
    owner: uuid.UUID
    written: int = 0

    def sql(self, statement: str) -> list[str]:
        return psql(self.database, statement)

    def clear(self) -> None:
        self.sql(
            "delete from procrastinate.procrastinate_jobs; "
            "delete from public.businesses; delete from public.llm_calls; "
            "delete from private.watch_beats; delete from private.watch_incidents; "
            "delete from private.watch_pickups"
        )

    def salon(
        self, *, live: bool = True, simulated: bool = True, status: str = "active"
    ) -> Salon:
        business, connection = uuid.uuid4(), uuid.uuid4()
        snapshot = uuid.uuid4() if live else None
        account = f"{'sim.' if simulated else ''}{uuid.uuid4().int % 10**12}"
        self.sql(
            "insert into public.businesses (id, name, time_zone, category, created_by) "
            f"values ('{business}', '{PLANTED_NAME}', 'Asia/Jerusalem', 'hair_salon', "
            f"'{self.owner}'); "
            "insert into public.business_members (business_id, user_id, role) values "
            f"('{business}', '{self.owner}', 'owner'); "
            "insert into public.channel_connections (id, business_id, channel, "
            "provider, provider_account_id, status) values "
            f"('{connection}', '{business}', 'whatsapp', 'whatsapp_cloud', "
            f"'{account}', '{status}')"
        )
        if snapshot is not None:
            self.sql(
                "insert into public.snapshots (id, business_id, version, "
                "schema_version, document, content_hash, size_chars, published_by) "
                f"values ('{snapshot}', '{business}', 1, 1, '{{}}', "
                f"'{'0' * 64}', 2, '{self.owner}'); "
                "insert into public.active_snapshots (business_id, snapshot_id) "
                f"values ('{business}', '{snapshot}')"
            )
        return Salon(business, connection, snapshot)

    def customer(self, salon: Salon) -> uuid.UUID:
        contact = uuid.uuid4()
        number = contact.int % 10**7
        self.sql(
            "insert into public.contacts (id, business_id, phone, phone_verified) "
            f"values ('{contact}', '{salon.business}', '+97250{number:07d}', true)"
        )
        return contact

    def message(
        self,
        salon: Salon,
        contact: uuid.UUID,
        *,
        age: int = 360,
        sent: int | None = None,
        handled: str = "turn",
        body: str = f"{PLANTED_TEXT} {PLANTED_SK}",
    ) -> str:
        """One inbound message received `age` seconds ago (sent `sent` seconds ago by
        the provider's clock, the same when not said)."""
        self.written += 1
        wamid = f"wamid.watch.{uuid.uuid4().hex}"
        self.sql(
            "insert into public.channel_messages (business_id, connection_id, "
            "contact_id, direction, provider_message_id, kind, handled_as, body, "
            "provider_timestamp, received_at) values "
            f"('{salon.business}', '{salon.connection}', '{contact}', 'inbound', "
            f"'{wamid}', 'text', '{handled}', $b${body}$b$, "
            f"now() - interval '{age if sent is None else sent} seconds', "
            f"now() - interval '{age} seconds')"
        )
        return wamid

    def conversation(
        self, salon: Salon, contact: uuid.UUID, *, age: int = 300
    ) -> uuid.UUID:
        assert salon.snapshot is not None
        conversation = uuid.uuid4()
        self.sql(
            "insert into public.conversations (id, business_id, snapshot_id, channel, "
            f"contact_id, created_at) values ('{conversation}', '{salon.business}', "
            f"'{salon.snapshot}', 'whatsapp', '{contact}', "
            f"now() - interval '{age} seconds')"
        )
        return conversation

    def turn(
        self,
        salon: Salon,
        conversation: uuid.UUID,
        sources: list[str],
        *,
        failed: dict[str, Any] | None = None,
        turn: int = 1,
        age: int = 300,
    ) -> None:
        """A turn that took `sources`: answered, or `turn_failed` with `failed`."""
        said = json.dumps({"sources": sources, "text": PLANTED_TEXT})
        end = "reply" if failed is None else "turn_failed"
        ended = json.dumps({"text": PLANTED_TEXT} if failed is None else failed)
        seq = turn * 2 - 1
        self.sql(
            "insert into public.conversation_events (business_id, conversation_id, "
            "seq, turn, kind, payload, message_key, created_at) values "
            f"('{salon.business}', '{conversation}', {seq}, {turn}, "
            f"'customer_message', $j${said}$j$::jsonb, '{uuid.uuid4()}', "
            f"now() - interval '{age} seconds'), "
            f"('{salon.business}', '{conversation}', {seq + 1}, {turn}, '{end}', "
            f"$j${ended}$j$::jsonb, null, now() - interval '{age} seconds')"
        )

    def handoff(self, salon: Salon, conversation: uuid.UUID) -> None:
        self.sql(
            "insert into public.handoffs (business_id, conversation_id, reason, "
            f"summary) values ('{salon.business}', '{conversation}', 'customer_asked', "
            f"'{PLANTED_TEXT}')"
        )

    def block(
        self, salon: Salon, contact: uuid.UUID, *, unblocked: int | None = None
    ) -> None:
        ends = (
            "null, null"
            if unblocked is None
            else f"now() - interval '{unblocked} seconds', '{self.owner}'"
        )
        self.sql(
            "insert into public.contact_blocks (business_id, contact_id, reason, "
            "source, blocked_at, blocked_by, unblocked_at, unblocked_by) values "
            f"('{salon.business}', '{contact}', 'spam', 'manual', "
            f"now() - interval '1 day', '{self.owner}', {ends})"
        )

    def job(
        self,
        salon: Salon,
        contact: uuid.UUID,
        *,
        status: str = "todo",
        delay: int = 0,
    ) -> None:
        """Her turn's job, waiting (`delay` seconds from now) or running."""
        lock = f"{salon.business}:whatsapp_turn:{contact}"
        self.sql(
            "insert into procrastinate.procrastinate_jobs (queue_name, task_name, "
            "queueing_lock, args, status, scheduled_at) values ('background', "
            f"'aibos.job', '{lock}', '{{}}', '{status}', "
            f"now() + interval '{delay} seconds')"
        )

    def failed_job(self, task: str, *, attempts: int, args: str = "{}") -> None:
        """A job of `task` that failed for good just now."""
        self.sql(
            "with job as (insert into procrastinate.procrastinate_jobs (queue_name, "
            "task_name, args, status, attempts) values ('background', "
            f"'{task}', '{args}', 'failed', {attempts}) returning id) "
            "insert into procrastinate.procrastinate_events (job_id, type) "
            "select id, 'failed' from job"
        )

    def llm(
        self,
        salon: Salon,
        outcome: str,
        *,
        age: int = 30,
        times: int = 1,
        cost: float = 0,
    ) -> None:
        row = (
            f"('{salon.business}', 'anthropic', 'claude-haiku-5-5', 'p1', 'reply', "
            f"0, 0, 0, 0, {cost}, 1, '{outcome}', now() - interval '{age} seconds')"
        )
        self.sql(
            "insert into public.llm_calls (business_id, provider, requested_model, "
            "prompt_version, purpose, input_tokens, output_tokens, cache_read_tokens, "
            "cache_creation_tokens, cost_usd, latency_ms, outcome, created_at) values "
            + ", ".join([row] * times)
        )
