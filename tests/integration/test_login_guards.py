"""The two logins' startup guards (T043 step 2, ADR-044 decision 4), on a real database.

Criterion 9: the API refuses to start on a `DATABASE_URL` login that may SET ROLE the
job or the queue role (the worker's URL in the API's place). Criterion 8, the guard
parts: a worker engine and the worker's queue pool refuse a login that may SET ROLE
`authenticated` (the API's URL in the worker's place), and take the worker's own login.

Where the logins come from: mode B before the merge window (the fixture's four
stand-ins, each with a random password: roles are cluster-wide, so nothing real is
created or changed), mode A in CI and after the window (the real `aibos_api` and
`aibos_worker`; the worker's password is the process's `WORKER_DATABASE_URL`, which
`make up` writes). Before the window the stand-ins are held to the same rule as the
real roles, because the guards read what a login can become, not its name.
"""

import asyncio
from collections.abc import Iterator

import psycopg
import pytest
from aibos_api.app import create_app
from aibos_api.core import db
from aibos_api.core.jobs.procrastinate_adapter import _QueueConnectionGuard
from aibos_api.core.settings import Settings, load_settings
from fastapi.testclient import TestClient
from pydantic import SecretStr

from tests.support.throwaway_db import (
    JobPrincipal,
    throwaway_database_with_principal,
    worker_password_from_environment,
)


@pytest.fixture(scope="module")
def build() -> Iterator[tuple[str, JobPrincipal]]:
    with throwaway_database_with_principal("t043g_") as (name, principal):
        assert principal is not None
        yield name, principal


class Logins:
    """The API's and the worker's URLs on the built database."""

    def __init__(self, database: str, principal: JobPrincipal) -> None:
        base = load_settings()
        api_password = (
            principal.api_password
            if principal.api_password is not None
            else base.engine_url.password
        )
        worker_password = principal.password or worker_password_from_environment()
        self.base = base
        self.api = SecretStr(
            base.engine_url.set(
                database=database, username=principal.api_login, password=api_password
            ).render_as_string(hide_password=False)
        )
        self.worker = SecretStr(
            base.engine_url.set(
                database=database, username=principal.login, password=worker_password
            ).render_as_string(hide_password=False)
        )
        self.passwords = [api_password, worker_password]

    def settings(self, database_url: SecretStr, worker: SecretStr) -> Settings:
        return self.base.model_copy(
            update={"database_url": database_url, "worker_database_url": worker}
        )


@pytest.fixture
def logins(build: tuple[str, JobPrincipal]) -> Logins:
    database, principal = build
    return Logins(database, principal)


def assert_no_secret(error: BaseException, logins: Logins) -> None:
    """Nothing in the chain of `error` holds a password or a URL."""
    seen: list[BaseException] = []
    link: BaseException | None = error
    while link is not None and link not in seen:
        seen.append(link)
        link = link.__cause__ or link.__context__
    for part in seen:
        for text in (str(part), repr(part)):
            assert "postgresql://" not in text and "postgresql+psycopg://" not in text
            assert not any(p and p in text for p in logins.passwords)


def test_the_api_refuses_to_start_on_the_workers_login(logins: Logins) -> None:
    """Criterion 9: the app's start-up stops with `UnsafeDatabaseRole` when
    `DATABASE_URL` is a login that can become the job or the queue role; the same app
    starts on the API login."""
    refused = logins.settings(logins.worker, logins.worker)
    with (
        pytest.raises(db.UnsafeDatabaseRole) as excinfo,
        TestClient(create_app(refused)),
    ):
        pytest.fail("the app started")  # pragma: no cover
    message = str(excinfo.value)
    assert "is a member of the role" in message
    assert "make up" in message
    assert_no_secret(excinfo.value, logins)

    with TestClient(create_app(logins.settings(logins.api, logins.worker))):
        pass  # the API's own login: no refusal


def test_the_api_startup_check_refuses_the_workers_login_and_leaves_no_transaction_open(
    logins: Logins,
) -> None:
    async def run() -> None:
        engine = db.create_engine(logins.settings(logins.worker, logins.worker))
        try:
            with pytest.raises(db.UnsafeDatabaseRole):
                await db.check_role_at_startup(engine)
        finally:
            await engine.dispose()
        engine = db.create_engine(logins.settings(logins.api, logins.worker))
        try:
            await db.check_role_at_startup(engine)  # passes, raises nothing
            async with engine.connect() as connection:
                assert not connection.in_transaction()
        finally:
            await engine.dispose()

    asyncio.run(run())


def test_a_worker_engine_refuses_the_apis_login_and_takes_its_own(
    logins: Logins,
) -> None:
    """Criterion 8 (the guard part): `create_engine(login="worker")` on the API's URL is
    refused at its first connection; on the worker's URL it connects as the worker."""

    async def run() -> None:
        engine = db.create_engine(
            logins.settings(logins.api, logins.api), login="worker"
        )
        try:
            with pytest.raises(db.UnsafeDatabaseRole, match="authenticated") as raised:
                await db.check_role_at_startup(engine, login="worker")
                async with engine.connect():
                    pass
            assert_no_secret(raised.value, logins)
        finally:
            await engine.dispose()
        engine = db.create_engine(
            logins.settings(logins.api, logins.worker), login="worker"
        )
        try:
            async with engine.connect() as connection:
                who = await connection.exec_driver_sql("select session_user::text")
                assert who.scalar_one() == engine.url.username
        finally:
            await engine.dispose()

    asyncio.run(run())


def test_the_workers_queue_pool_refuses_the_apis_login_and_takes_its_own(
    logins: Logins,
) -> None:
    """Criterion 8 (the guard part): the check every connection of the worker's queue
    pool and its LISTEN connection runs refuses the API's login (it can become
    `authenticated`) with the worker-side text, and passes the worker's login."""

    async def refusal(url: SecretStr) -> str | None:
        connection = await psycopg.AsyncConnection.connect(
            url.get_secret_value().replace("+psycopg", ""), connect_timeout=5
        )
        try:
            return await _QueueConnectionGuard._refusal(connection)
        finally:
            await connection.close()

    async def run() -> None:
        refused = await refusal(logins.api)
        assert refused is not None
        assert "authenticated" in refused and "WORKER_DATABASE_URL" in refused
        assert await refusal(logins.worker) is None

    asyncio.run(run())
