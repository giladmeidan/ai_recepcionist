"""Salons with old rows, for the clean-up's tests (T384), written as `postgres` into a
throwaway database. Nothing waits for time to pass: a row says how many days old it is.

`chat` writes everything a real chat leaves behind, each part `days` old."""

import json
import uuid
from collections.abc import Sequence
from dataclasses import dataclass
from typing import Any

from aibos_api.core.retention_settings import RetentionSettings
from aibos_api.modules.diary.calendar_adapter import request_key_of

from tests.support.throwaway_db import psql

DAYS = RetentionSettings().days()
DAYS_SQL = f"'{json.dumps(DAYS)}'::jsonb"
KINDS = (
    "chats",
    "messages",
    "practice",
    "simulations",
    "drafts",
    "appointments",
    "contacts",
    "versions",
    "suggestions",
    "files",
)
HASH_LIVE = "a" * 64


def ago(days: float) -> str:
    return f"now() - interval '{days} days'"


def text_of(value: str | None) -> str:
    return "null" if value is None else "$v$" + value + "$v$"


def id_of(value: uuid.UUID | None) -> str:
    return "null" if value is None else f"'{value}'"


@dataclass(frozen=True)
class Salon:
    business: uuid.UUID
    connection: uuid.UUID
    live: uuid.UUID
    staff: uuid.UUID


@dataclass(frozen=True)
class Customer:
    id: uuid.UUID
    phone: str | None
    user_id: str


@dataclass
class World:
    database: str
    owner: uuid.UUID

    def sql(self, statement: str) -> list[str]:
        return psql(self.database, statement)

    def count(self, table: str, where: str = "true") -> int:
        return int(self.sql(f"select count(*) from {table} where {where}")[0])

    def clear(self) -> None:
        self.sql(
            "delete from procrastinate.procrastinate_jobs; "
            "delete from public.businesses; delete from public.llm_calls; "
            "delete from private.watch_pickups; delete from private.retention_switch; "
            "delete from private.retention_runs"
        )

    def switch(self, on: bool = True) -> None:
        self.sql(
            "insert into private.retention_switch default values"
            if on
            else "delete from private.retention_switch"
        )

    def counts(self, salon: Salon) -> dict[str, int]:
        """What the count says is due: only the kinds that are not 0."""
        (found,) = self.sql(
            f"select private.retention_counts('{salon.business}', {DAYS_SQL})"
        )
        counts: dict[str, int] = json.loads(found)
        assert set(counts) == set(KINDS)
        return {kind: number for kind, number in counts.items() if number}

    # --- a salon ---

    def salon(self) -> Salon:
        made = Salon(uuid.uuid4(), uuid.uuid4(), uuid.uuid4(), uuid.uuid4())
        b = made.business
        self.sql(
            "insert into public.businesses (id, name, time_zone, category, created_by, "
            f"created_at) values ('{b}', 'Salon', 'Asia/Jerusalem', 'hair_salon', "
            f"'{self.owner}', {ago(3000)}); "
            "insert into public.business_members (business_id, user_id, role) values "
            f"('{b}', '{self.owner}', 'owner'); "
            "insert into public.channel_connections (id, business_id, channel, "
            "provider, provider_account_id) values "
            f"('{made.connection}', '{b}', 'whatsapp', 'whatsapp_cloud', "
            f"'sim.{b.int % 10**12}'); "
            "insert into public.diary_staff (id, business_id, name) values "
            f"('{made.staff}', '{b}', 'Dana')"
        )
        self.version(made, 1, days=2000, snapshot=made.live, content=HASH_LIVE)
        self.sql(
            "insert into public.active_snapshots (business_id, snapshot_id) values "
            f"('{b}', '{made.live}')"
        )
        return made

    def snapshot(
        self,
        salon: Salon,
        *,
        days: float,
        version: int | None = None,
        snapshot: uuid.UUID | None = None,
        content: str | None = None,
    ) -> uuid.UUID:
        made = snapshot or uuid.uuid4()
        self.sql(
            "insert into public.snapshots (id, business_id, version, schema_version, "
            "document, content_hash, size_chars, published_by, created_at) values "
            f"('{made}', '{salon.business}', {version or 'null'}, 1, '{{}}', "
            f"'{content or made.hex * 2}', 2, '{self.owner}', {ago(days)})"
        )
        return made

    def version(
        self, salon: Salon, number: int, *, days: float, **more: Any
    ) -> uuid.UUID:
        """A published version and the log's line of it."""
        made = self.snapshot(salon, days=days, version=number, **more)
        self.moved(salon, made, days=days)
        return made

    def moved(
        self,
        salon: Salon,
        snapshot: uuid.UUID,
        *,
        days: float,
        action: str = "snapshot.published",
    ) -> None:
        self.sql(
            "insert into public.audit_events (business_id, actor_user_id, action, "
            "target_type, target_id, created_at) values "
            f"('{salon.business}', '{self.owner}', '{action}', 'snapshot', "
            f"'{snapshot}', {ago(days)})"
        )

    def go_live(self, salon: Salon, snapshot: uuid.UUID) -> None:
        self.sql(
            f"update public.active_snapshots set snapshot_id = '{snapshot}' "
            f"where business_id = '{salon.business}'"
        )

    # --- a customer ---

    def customer(
        self, salon: Salon, *, days: float = 1000, phone: str | None = "new"
    ) -> Customer:
        contact = uuid.uuid4()
        if phone == "new":
            phone = f"+97250{contact.int % 10**7:07d}"
        made = Customer(contact, phone, f"IL.{contact.hex}")
        self.sql(
            "insert into public.contacts (id, business_id, phone, phone_verified, "
            f"created_at) values ('{contact}', '{salon.business}', {text_of(phone)}, "
            f"{'false' if phone is None else 'true'}, {ago(days)}); "
            "insert into public.contact_identities (business_id, channel, "
            "provider_user_id, contact_id, created_at) values "
            f"('{salon.business}', 'whatsapp', '{made.user_id}', '{contact}', "
            f"{ago(days)})"
        )
        return made

    def block(self, salon: Salon, customer: Customer, *, closed: bool) -> None:
        ends = f"{ago(800)}, '{self.owner}'" if closed else "null, null"
        self.sql(
            "insert into public.contact_blocks (business_id, contact_id, blocked_at, "
            "blocked_by, unblocked_at, unblocked_by) values "
            f"('{salon.business}', '{customer.id}', {ago(900)}, '{self.owner}', {ends})"
        )

    def message(
        self,
        salon: Salon,
        customer: Customer,
        *,
        days: float,
        body: str = "hello",
        conversation: uuid.UUID | None = None,
    ) -> str:
        wamid = f"wamid.{uuid.uuid4().hex}"
        self.sql(
            "insert into public.channel_messages (business_id, connection_id, "
            "contact_id, conversation_id, direction, provider_message_id, kind, "
            "handled_as, body, provider_timestamp, received_at, created_at) values "
            f"('{salon.business}', '{salon.connection}', '{customer.id}', "
            f"{id_of(conversation)}, 'inbound', '{wamid}', 'text', 'turn', "
            f"{text_of(body)}, {ago(days)}, {ago(days)}, {ago(days)})"
        )
        return wamid

    # --- chats ---

    def bare_chat(
        self,
        salon: Salon,
        customer: Customer | None,
        *,
        days: float,
        channel: str = "whatsapp",
        snapshot: uuid.UUID | None = None,
    ) -> uuid.UUID:
        made = uuid.uuid4()
        self.sql(
            "insert into public.conversations (id, business_id, snapshot_id, channel, "
            f"contact_id, created_at) values ('{made}', '{salon.business}', "
            f"'{snapshot or salon.live}', '{channel}', "
            f"{id_of(customer.id if customer else None)}, {ago(days)})"
        )
        return made

    def event(
        self,
        salon: Salon,
        chat: uuid.UUID,
        seq: int,
        *,
        days: float,
        sources: Sequence[str] | str | None = None,
        words: str = "hello",
        turn: int = 1,
    ) -> None:
        """What she said (with `sources`, the messages it took), or the answer."""
        said = sources is not None
        payload = json.dumps(
            {"text": words, "sources": sources}
            if said
            else {
                "outcome": "unknown",
                "parts": [{"type": "text", "text": words}],
                "facts": [],
            }
        )
        self.sql(
            "insert into public.conversation_events (business_id, conversation_id, "
            "seq, turn, kind, payload, message_key, created_at) values "
            f"('{salon.business}', '{chat}', {seq}, {turn}, "
            f"'{'customer_message' if said else 'reply'}', "
            f"{text_of(payload)}::jsonb, {id_of(uuid.uuid4() if said else None)}, "
            f"{ago(days)})"
        )

    def chat(
        self,
        salon: Salon,
        customer: Customer,
        *,
        days: float,
        words: str = "hello",
        name: str = "Rina",
        phone: str | None = None,
        snapshot: uuid.UUID | None = None,
    ) -> uuid.UUID:
        """A WhatsApp chat with one turn and a row in every table that holds a chat's:
        two messages from her, one from us, a lead, a handoff, a staff reply, ..."""
        phone = phone or customer.phone or "+972500000000"
        made = self.bare_chat(salon, customer, days=days, snapshot=snapshot)
        sources = [
            self.message(salon, customer, days=days, body=words) for _ in range(2)
        ]
        self.event(salon, made, 1, days=days, sources=sources, words=words)
        self.event(salon, made, 2, days=days, words=words)
        key = f"('{salon.business}', '{made}'"
        reply, at = uuid.uuid4(), ago(days)
        self.sql(
            "insert into public.tool_invocations (business_id, conversation_id, turn, "
            f"status, error_code, created_at) values {key}, 1, 'refused', 'x', {at}); "
            "insert into public.messages_taken (business_id, conversation_id, "
            "customer_name, phone, message, created_at) values "
            f"{key}, {text_of(name)}, '{phone}', {text_of(words)}, {at}); "
            "insert into public.leads (business_id, conversation_id, customer_name, "
            "phone, note, created_at) values "
            f"{key}, {text_of(name)}, '{phone}', {text_of(words)}, {at}); "
            "insert into public.handoffs (business_id, conversation_id, reason, "
            f"summary, created_at) values {key}, 'asked', {text_of(words)}, {at}); "
            "insert into public.staff_replies (id, business_id, conversation_id, "
            "author_id, body, client_key, created_at) values "
            f"('{reply}', '{salon.business}', '{made}', '{self.owner}', "
            f"{text_of(words)}, 'k', {at}); "
            "insert into public.conversation_resumes (business_id, conversation_id, "
            f"resumed_by, created_at) values {key}, '{self.owner}', {at}); "
            "insert into public.channel_messages (business_id, connection_id, "
            "contact_id, conversation_id, direction, kind, delivery_status, turn, "
            "part, staff_reply_id, received_at, created_at) values "
            f"('{salon.business}', "
            f"'{salon.connection}', '{customer.id}', '{made}', 'outbound', 'text', "
            f"'read', 1, 1, null, {at}, {at}), ('{salon.business}', "
            f"'{salon.connection}', '{customer.id}', '{made}', 'outbound', 'text', "
            f"'read', null, null, '{reply}', {at}, {at})"
        )
        self.llm_call(salon, made, days=days)
        return made

    def llm_call(
        self, salon: Salon, chat: uuid.UUID | None, *, days: float, cost: float = 0.01
    ) -> None:
        self.sql(
            "insert into public.llm_calls (business_id, conversation_id, provider, "
            "requested_model, prompt_version, purpose, input_tokens, output_tokens, "
            "cache_read_tokens, cache_creation_tokens, cost_usd, latency_ms, outcome, "
            f"created_at) values ('{salon.business}', {id_of(chat)}, 'anthropic', "
            f"'claude-haiku-5-5', 'p1', 'reply', 1, 1, 0, 0, {cost}, 1, 'success', "
            f"{ago(days)})"
        )

    # --- appointments ---

    def booking(
        self,
        salon: Salon,
        *,
        ended: float,
        customer: Customer | None = None,
        chat: uuid.UUID | None = None,
        phone: str | None = None,
        name: str = "Rina",
        made: float | None = None,
        provider: str = "google",
        simulated: bool = False,
    ) -> uuid.UUID:
        """A booking that ended `ended` days ago (negative: still to come)."""
        booking = uuid.uuid4()
        phone = phone or (customer.phone if customer else None) or "+972500000001"
        self.sql(
            "insert into public.bookings (id, business_id, conversation_id, "
            "booking_key, event_id, calendar_provider, service_id, service_name, "
            "starts_at, ends_at, customer_name, phone, created_at, simulated, "
            f"contact_id) values ('{booking}', '{salon.business}', {id_of(chat)}, "
            f"'{booking}', '{booking.hex}', '{provider}', '{uuid.uuid4()}', 'Cut', "
            f"{ago(ended)} - interval '30 minutes', {ago(ended)}, {text_of(name)}, "
            f"'{phone}', {ago(ended + 7 if made is None else made)}, {simulated}, "
            f"{id_of(customer.id if customer and chat else None)})"
        )
        return booking

    def diary(
        self,
        salon: Salon,
        *,
        ended: float,
        phone: str = "+972500000001",
        name: str = "Rina",
        status: str = "booked",
        made: float | None = None,
        answer: str = "yes",
        by_staff: bool = False,
        service: uuid.UUID | None = None,
    ) -> uuid.UUID:
        """A row of our diary: the receptionist's (its key is made from an event id, so
        of version 5), or one that staff added on the screen."""
        appointment = uuid.uuid4()
        key = uuid.uuid4() if by_staff else request_key_of(appointment.hex)
        answers = json.dumps([{"question": "Long hair?", "answer": answer}])
        self.sql(
            "insert into public.diary_appointments (id, business_id, staff_id, "
            "service_id, service_name, starts_at, ends_at, customer_name, phone, "
            "status, request_key, created_at, answers) values "
            f"('{appointment}', '{salon.business}', '{salon.staff}', "
            f"'{service or uuid.uuid4()}', 'Cut', "
            f"{ago(ended)} - interval '30 minutes', "
            f"{ago(ended)}, {text_of(name)}, '{phone}', '{status}', "
            f"'{key}', {ago(ended + 7 if made is None else made)}, "
            f"{text_of(answers)}::jsonb)"
        )
        return appointment

    def waits(
        self,
        salon: Salon,
        *,
        phone: str = "+972500000001",
        name: str = "Rina",
        made: float = 0,
        last: int = 5,
        zone: str = "Asia/Jerusalem",
        any_time: bool = False,
        service: uuid.UUID | None = None,
    ) -> uuid.UUID:
        """A waiting request written `made` days ago, whose last day is `last` days
        from the salon's today (T394)."""
        request = uuid.uuid4()
        day = f"((now() at time zone '{zone}')::date + {last})"
        self.sql(
            "insert into public.diary_waitlist (id, business_id, customer_name, phone, "
            "service_id, any_time, first_day, last_day, created_at) values "
            f"('{request}', '{salon.business}', {text_of(name)}, '{phone}', "
            f"'{service or uuid.uuid4()}', {any_time}, {day} - 1, {day}, {ago(made)})"
        )
        return request

    def same(self, salon: Salon, booking: uuid.UUID, appointment: uuid.UUID) -> None:
        """A switch of diaries (T354) wrote down that they are one appointment: the
        event of this booking is the one that stands for this row of our diary."""
        self.sql(
            "insert into public.diary_copies (business_id, event_id, appointment_id, "
            f"account) values ('{salon.business}', '{booking.hex}', "
            f"'{appointment}', '{'a' * 64}')"
        )

    def books_in(self, salon: Salon, mode: str) -> None:
        self.sql(
            "insert into public.diary_settings (business_id, mode) values "
            f"('{salon.business}', '{mode}') "
            "on conflict (business_id) do update set mode = excluded.mode"
        )

    # --- simulations, suggestions, files, jobs ---

    def simulation(
        self,
        salon: Salon,
        snapshot: uuid.UUID,
        *,
        days: float,
        passed: Sequence[bool] = (True, True),
        scenarios: int = 2,
        short: bool = False,
        prompt: str = "p1",
        result_days: float | None = None,
        unsafe: bool = False,
    ) -> uuid.UUID:
        """A run with a chat, a booking and a lead for each result it has."""
        run = uuid.uuid4()
        checks = '[{"code": "x", "passed": false, "safety": true}]' if unsafe else "[]"
        self.sql(
            "insert into public.simulation_runs (id, business_id, snapshot_id, mode, "
            "scenario_count, generator_version, prompt_version, clock_at, started_by, "
            f"created_at) values ('{run}', '{salon.business}', '{snapshot}', 'text', "
            f"{scenarios}, '{'g1-short-v2' if short else 'g1'}', '{prompt}', "
            f"{ago(days)}, '{self.owner}', {ago(days)})"
        )
        for number, ok in enumerate(passed, start=1):
            chat = self.bare_chat(
                salon, None, days=days, channel="simulation", snapshot=snapshot
            )
            self.event(salon, chat, 1, days=days, sources=[])
            self.booking(salon, ended=days - 7, made=days, chat=chat, simulated=True)
            self.sql(
                "insert into public.simulation_results (business_id, run_id, "
                "scenario_key, ordinal, kind, conversation_id, passed, checks, "
                f"created_at) values ('{salon.business}', '{run}', 's{number}', "
                f"{number}, 'booking', '{chat}', {ok}, '{checks}', "
                f"{ago(days if result_days is None else result_days)})"
            )
        return run

    def suggestion(
        self,
        salon: Salon,
        *,
        status: str,
        decided: float | None,
        entry: uuid.UUID | None = None,
        created: float | None = None,
        kind: str = "service",
    ) -> uuid.UUID:
        """A service suggested by the interview (the owner's own save where it was
        undone), decided `decided` days ago."""
        made, owners = uuid.uuid4(), status == "undone"
        applied = status in ("approved", "undone")
        at = ago(decided or 0) if decided is not None else "null"
        who = id_of(self.owner if decided is not None else None)
        self.sql(
            "insert into public.proposals (id, business_id, kind, entry_id, status, "
            "source, suggested, change_id, after, created_at, decided_by, decided_at) "
            "values "
            f"('{made}', '{salon.business}', '{kind}', {id_of(entry)}, '{status}', "
            f"'{'owner' if owners else 'interview'}', "
            f"{'null' if owners else text_of(json.dumps({'name': 'Cut'}))}::jsonb, "
            f"{id_of(uuid.uuid4() if owners else None)}, "
            f"{text_of(json.dumps({'name': 'Cut'})) if applied else 'null'}::jsonb, "
            f"{ago(created if created is not None else (decided or 0) + 1)}, "
            f"{who}, {at})"
        )
        return made

    def service(self, salon: Salon) -> uuid.UUID:
        made = uuid.uuid4()
        self.sql(
            "insert into public.services (id, business_id, name, price_kind, "
            "price_amount, duration_minutes) values "
            f"('{made}', '{salon.business}', '{made.hex}', 'fixed', 100, 30)"
        )
        return made

    def file(
        self, salon: Salon, *, days: float, status: str = "done", kind: str = "file"
    ) -> uuid.UUID:
        made = uuid.uuid4()
        failure = "'damaged'" if status == "failed" else "null"
        sha = made.hex * 2
        facts = f"'pdf', 10, '{sha}'" if kind == "file" else "null, null, null"
        address = "'https://dana-salon.example/'" if kind == "website" else "null"
        over = ago(days) if status in ("done", "failed") else "null"
        self.sql(
            "insert into public.knowledge_sources (id, business_id, kind, name, "
            "file_type, size_bytes, sha256, address, status, failure_code, pages, "
            f"characters, created_by, created_at, finished_at) values ('{made}', "
            f"'{salon.business}', '{kind}', 'prices.pdf', {facts}, {address}, "
            f"'{status}', {failure}, 1, 10, '{self.owner}', {ago(days + 1)}, {over})"
        )
        return made

    def bill(self, salon: Salon, *, days: float) -> None:
        """A closed period with a line, paid by a charge."""
        sub, bill, b = uuid.uuid4(), uuid.uuid4(), salon.business
        first, end = f"({ago(days + 30)})::date", f"({ago(days)})::date"
        self.sql(
            "insert into public.billing_subscriptions (id, business_id, status, cycle, "
            f"anchor_date, catalog_version) values ('{sub}', '{b}', 'active', "
            f"'monthly', {first}, 1); "
            "insert into public.billing_statements (id, business_id, subscription_id, "
            "period_number, period_first_day, period_end_day, period_days, "
            "period_start, period_end, catalog_version, currency, net_minor, "
            "vat_minor, gross_minor, vat_basis_points, carry_forward_minor, usage, "
            f"fingerprint, created_at) values ('{bill}', '{b}', '{sub}', 1, {first}, "
            f"{end}, {end} - {first}, {ago(days + 30)}, {ago(days)}, 1, 'ILS', 100, "
            f"18, 118, 1800, 0, '{{}}', '{'0' * 64}', {ago(days)}); "
            "insert into public.billing_statement_lines (business_id, statement_id, "
            "position, kind, price_id, quantity, amount_minor, currency, created_at) "
            f"values ('{b}', '{bill}', 1, 'base', 'plan.basic.monthly.ils.v1', 1, 100, "
            f"'ILS', {ago(days)}); "
            "insert into public.billing_charges (business_id, statement_id, attempt, "
            "idempotency_key, amount_minor, currency, status, provider_reference, "
            f"document_number, settled_at, created_at) values ('{b}', '{bill}', 1, "
            f"'{bill}:1', 118, 'ILS', 'succeeded', 'r', 'd', {ago(days)}, {ago(days)})"
        )

    def job(self, *, status: str, days: float, last: float | None = None) -> int:
        """A finished job of the queue: its events are `days` old, and the last one
        `last`."""
        made = self.sql(
            "insert into procrastinate.procrastinate_jobs (queue_name, task_name, "
            "args) values ('background', 'aibos.job', '{}') returning id"
        )[0]
        self.sql(
            f"update procrastinate.procrastinate_jobs set status = '{status}' "
            f"where id = {made}; "
            "update procrastinate.procrastinate_events "
            f"set at = {ago(days)} where job_id = {made}; "
            "update procrastinate.procrastinate_events "
            f"set at = {ago(days if last is None else last)} where id = (select "
            f"max(id) from procrastinate.procrastinate_events where job_id = {made})"
        )
        return int(made)
