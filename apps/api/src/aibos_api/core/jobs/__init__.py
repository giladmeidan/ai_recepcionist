"""The job queue: a port, a fake and one adapter (ADR-016).

- `port.py`: `JobQueuePort`, `JobDefinition`, `JobContext`, the errors, `BusinessScope`
  and the validation and execution steps both implementations call.
- `fake.py`: `InMemoryJobQueue`, the synchronous in-process queue tests use.
- `procrastinate_adapter.py`: `ProcrastinateJobQueue`, the only file in the repo that
  imports the `procrastinate` library.
- `business.py`: `apply_job_business`, which a caller runs first in the transaction that
  enqueues, so the queue's SQL function knows the business (ADR-018).

Import from the submodules. Nothing is re-exported here, so importing the port never
loads the library, and the API process never opens a queue connection.
"""
