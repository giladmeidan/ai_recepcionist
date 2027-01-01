# ADR-051: Our own watch inside the workers, and alerts behind a mail port

## Status

Accepted, 1 January 2027 (approved with the T381 brief; the owner chose email alerts).

## Context

When a worker died, the model's key was refused or a job gave up, customers simply got no answer and nobody was told.
The owner is one person with no operations service, nothing paid is allowed before Phase 4, and everything must run on a
laptop. What is wrong is in our own database (jobs, messages, model calls, connections), across every business, which no
user and no job may read (ADR-020, ADR-044).

## Decision

- **Every serving worker process keeps the watch**, whatever its lane. It says its lane is alive on a loop of its own
  (every 15 s, and at a clean stop) and looks every 30 s; one at a time decides, under a transaction lock; the database
  allows one open incident per kind and connection. So no new process, no scheduler, and each lane watches the other. A
  deploy under 2 minutes raises nothing; a dead lane is told within 3 minutes.
- **Tables in `private`, reached only by bounded `SECURITY DEFINER` functions**: the worker's login for the watch, the
  API's login for one health function that answers part names only. They hold codes, ids, counts and times.
- **One incident per fault**, not per customer, with a start, a reminder every 6 hours and an end. What counts as an
  unanswered message is the worker's own "not taken" rule (a test holds the two copies together); the same function
  finds whom to queue again, at most 3 times.
- **Each read fails by itself.** The waiting messages and the other numbers have their own time limit and savepoint;
  the pick-up runs after either failed. With no complete look for 5 minutes, that is an incident of its own
  (`watch_stale`), and the health address says it from the last look's time.
- **A customer's turn that failed for good is its own kind**, so another job's open incident does not hide it. A file
  or website reading that fails by design is the owner's to see, not the operator's.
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
- Each worker process adds short queries every 15 and 30 s. The read of waiting messages grows with the day's messages
  and turns (on a laptop: 0.2 to 0.5 s for 60,000 messages of 3 contacts with 1,000 turns each; 0.3 s for 30,000 of
  10,000 contacts); past its 8 s it fails and `watch_stale` says so. It shares the ticks' two connections; the database
  has 1 left over.
- A member of a business may insert its own `llm_calls` rows (her session logs her calls), so rows of hers could raise
  a false `model_failing`, or her `ok` rows hide a real one. Neither is reachable today: the Data API is off, so no path
  of the product lets her write a row by hand. Nothing but the alert acts on the count.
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
