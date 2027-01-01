# ADR-051: Our own watch inside the workers, and alerts behind a mail port

## Status

Accepted, 1 January 2027 (approved with the T381 brief; the owner chose email alerts).

## Context

When a worker died, the model's key was refused or a job gave up, customers simply got no answer and nobody was told.
The owner is one person with no operations service, nothing paid is allowed before Phase 4, and everything must run on a
laptop. What is wrong is in our own database (jobs, messages, model calls, connections), across every business, which no
user and no job may read (ADR-020, ADR-044).

## Decision

- **Every serving worker process keeps the watch**, whatever its lane, once a minute. Each writes its lane's sign of
  life; one at a time decides, under a transaction lock; the database allows one open incident per kind and connection.
  So no new process, no scheduler, and each lane watches the other.
- **Tables in `private`, reached only by bounded `SECURITY DEFINER` functions**: the worker's login for the watch, the
  API's login for one health function that answers part names only. They hold codes, ids, counts and times.
- **One incident per fault**, not per customer, with a start, a reminder every 6 hours and an end. What counts as an
  unanswered message is the worker's own "not taken" rule; the same function finds whom to queue again, at most 3 times.
- **`AlertPort`** with a fake and an SMTP adapter on the standard library. The log line with a fixed name comes first and
  always; the mail is owed in the incident's row and sent by a loop of its own, so a dead mail server delays nothing.
- **`GET /health/service`**, behind a key and absent without it, for a monitor outside: the one thing that can speak when
  every worker is dead.
- The job role may update `last_checked_at`, `last_check_code` and `updated_at` of its own business's connection, so a
  refused send marks it (the ADR-020 policy shape, column grants).

## Consequences

Good:

- No new dependency, service or account; all of it runs and is tested locally.
- Alerts hold no customer data, and any log or uptime service can be added without changing code.

Bad:

- A watch inside what it watches is silent when all of it is down: an outside monitor is still needed, and none is set up.
- Each worker process adds short queries every minute; the read of waiting messages grows with the day's messages
  (about 0.12 s for 10,000 on a laptop). It shares the ticks' two connections; the database has 1 left over.
- A member of a business may insert its own `llm_calls` rows (they are logged in her session), so one could raise a
  false `model_failing`. It tells the operator only, and nothing else acts on it.
- Mail is one more thing that can fail quietly: `alert mail failed` is only a log line.

## Alternatives considered

- **A hosted monitor or error service** (Sentry, Better Stack and the like). An account and money, and it cannot see an
  unanswered message without us sending it one. It can still read the log lines and the health address later.
- **A third worker process only for watching.** One more thing to run and to die unnoticed, and it needs the same grants.
- **A `SELECT` for the worker on the tables across businesses.** It would break "no cross-business read but a bounded
  function" (ADR-044).
- **An alert per failed turn.** One outage would be hundreds of mails.

## Revisit when

The first pilot has a server (choose the outside monitor and the mail account), a second machine runs workers, or a day
holds more than 100,000 WhatsApp messages (keep counts instead of scanning).
