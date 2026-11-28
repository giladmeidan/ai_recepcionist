"""The job queue: a port, a fake and one adapter (ADR-016).

- `port.py`: `JobQueuePort`, `JobDefinition`, `JobContext` (with the handler's
  `session`), the errors, `BusinessScope` and the validation and execution steps both
  implementations call.
- `fake.py`: `InMemoryJobQueue`, the synchronous in-process queue tests use, and
  `unscoped`, its default scope (an unbound session; no real worker has a default).
- `procrastinate_adapter.py`: `ProcrastinateJobQueue`, the only file in the repo that
  imports the `procrastinate` library.
- `business.py`: `apply_job_business`, which a caller runs first in the transaction that
  enqueues, so the queue's SQL function knows the business (ADR-018), and
  `business_scope` (built on an engine), the scope a real worker runs every handler in:
  one session, one transaction that starts with `apply_job_business` (ADR-018
  Decision 9), and `open_business_scope`, which builds it from the settings on an
  engine of its own and disposes that engine (the worker process, T034).

Import from the submodules. Nothing is re-exported here, so importing the port never
loads the library, and the API process never opens a queue connection.
"""
