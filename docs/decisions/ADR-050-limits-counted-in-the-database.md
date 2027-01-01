# ADR-050: Limits that protect an allowance are counted in the database

## Status

Accepted, 1 January 2027 (approved with the T383 plan; dated notes in ADR-039 and ADR-047).

## Context

The API counted two kinds of limit in one process's memory: a user's allowance (Brain writes, diary writes, publish and
rollback, chats on the draft; T051, T347, T368) and a salon's places (practice and setup answers, the preferences
suggestion). A second copy of the server would allow each of them twice, and a restart forgot them. The owner wants a
second copy to take requests when one is not enough or stops. No hosting vendor is chosen, and Redis is not in use
before Phase 4.

## Decision

1. A count that protects a user's or a salon's allowance lives in the database. A count that protects one copy (20
   answers at once, the inbox's list gate, calls in flight under the platform's AI cap) stays in that copy's memory.
2. One table, `private.limit_uses` (`kind`, `subject_id`, `expires_at`). It is not a tenant table: no `business_id`, no
   foreign key. RLS is on and forced with no policy, and no role is granted anything. It is reached only through three
   `SECURITY DEFINER` functions, executable by `authenticated` alone: `take_allowance` (the user comes from the claims,
   never from an argument), `take_place` (a member of the salon) and `leave_place` (a place only, a member only).
3. A take holds one advisory lock on the kind and the id and uses the database's clock, never a copy's. It is a sliding
   window, as before. A successful take also removes at most 50 expired rows; there is no cleaning job.
4. Each take is a short transaction of its own, over before the route's session opens. The port is `LimitStore`:
   `DatabaseLimits`, and `MemoryLimits` as the fake, which the app never picks by itself.
5. **It fails closed** (owner): a limit that cannot be checked refuses the change, 503. So the migration is applied
   before the code runs.
6. A place is a lease of 120 s, not renewed, so a copy that died frees its places by itself. A member removed while
   their answer runs cannot give its place back (`leave_place` is for members), so it waits for the lease.
7. Every copy reads the numbers from its own settings, so **all copies need the same values**.
8. The database checks only that the numbers are within the settings' bounds; the caller says how many and how long.
   **The numbers therefore bind the application, not a database login that bypasses it.**
9. The platform's AI cap stays per process (owner: the answers running in the other copy may pass it; ADR-039).
10. The API's pools are settings (`API_DATABASE_CONNECTIONS` 12, `API_SPEND_GATE_CONNECTIONS` 2,
    `API_WEBHOOK_CONNECTIONS` 4, no overflow), so that two copies and both workers fit the database
    (`docs/runbooks/job-queue.md`, "Connections, at most").

## Consequences

Good:

- Two copies share every allowance, and a restart gives nobody a new one. No new service, no new job.

Bad:

- One more short transaction on each counted change and each answer.
- A database that cannot count refuses the changes it could perhaps still have made.
- A copy that dies keeps its salons' places for up to 120 s; a suggestion cut by a restart keeps its button busy as long.
- The counts hold a connection for a moment out of a smaller pool: a request can wait for one.

## Alternatives considered

- **One row per user with a list of times.** One update, but 120 times rewritten on every save, and places need rows.
- **A fixed window per minute.** One number, but not the limits we have.
- **Counting at the load balancer, or in Redis.** No vendor is chosen and neither is in use before the pilot.

## Revisit when

A third copy is needed (the connections no longer fit), the count shows in the latency of a save, something other than
the application gets a database session that may call the functions, or Redis arrives for another reason.
