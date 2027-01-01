"""The jobs the API can queue are the jobs the worker can run (T207 review Q9).

A queue refuses a job it does not know, so a job bound in the worker and forgotten in
the API's list made `POST /sources/website` answer 500 for every address. The API's real
process (`create_app()` with no arguments) is built with no database and no key, and its
queue's known jobs must be the worker's handlers, less the sample job that only
`--enqueue-sample` queues from the worker's own process and the billing close and the
calendar reconcile, which only the worker's own ticks queue (T455, T331)."""

import pytest
from aibos_api import app as app_module
from aibos_api.app import create_app
from aibos_api.core.settings import Settings
from aibos_api.modules.channels import CHANNEL_JOBS
from aibos_api.modules.llm import LLMSettings, _claude
from aibos_workers.billing import BILLING_CLOSE, BILLING_COLLECT
from aibos_workers.calendar_reconcile import CALENDAR_RECONCILE
from aibos_workers.retention import RETENTION_CLEAN
from aibos_workers.sample import PING
from aibos_workers.worker import HANDLERS
from pydantic import SecretStr


def test_the_api_queue_knows_what_the_worker_handles_but_the_jobs_only_it_queues(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    settings = Settings(
        database_url=SecretStr("postgresql://u:p@127.0.0.1:1/none"),
        supabase_url="http://127.0.0.1:54321",
        llm_platform_daily_cap_usd=5,
    )
    monkeypatch.setattr(app_module, "load_settings", lambda: settings)
    monkeypatch.setattr(
        _claude, "load_llm_settings", lambda: LLMSettings(anthropic_api_key=None)
    )
    queue = create_app().state.job_queue
    handled = {b.definition.name for b in HANDLERS} - {
        PING.name,
        BILLING_CLOSE.name,
        BILLING_COLLECT.name,
        CALENDAR_RECONCILE.name,
        RETENTION_CLEAN.name,
    }
    # T315 step 3: the webhook queues `channels.whatsapp_turn`; the worker binds its
    # handler in step 4, which deletes this line and the import.
    handled |= {job.name for job in CHANNEL_JOBS}
    assert set(queue._known) == handled
