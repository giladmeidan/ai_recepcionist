# ADR-019: Tenant membership policies

## Status

Accepted, 28 November 2026. Replaces the "Recommended approach" in `docs/references/rls-from-fastapi.md` (a `SECURITY DEFINER` helper in every policy). Builds on ADR-017 (role, context, grants).

## Context

T008 adds the first two tenant tables: `businesses` (the tenant root, with `id`, not `business_id`) and `business_members` (who belongs, in which role: `owner`, `administrator`, `operator`, `viewer`; product plan WS-3). Every Brain table in T101 will copy the pattern. Facts found on the local stack (PG 17.12): a policy that reads a table whose policy reads the first one fails at run time with 42P17 "infinite recursion detected in policy", even when the two policies are for different commands; table owners that are `BYPASSRLS` (`postgres`) skip RLS, so a `SECURITY DEFINER` function owned by `postgres` reads a table unfiltered. Local email confirmation is off, so anyone can sign up as any address (T007 S6).

## Decision

1. **Membership is a plain subquery.** A tenant table's policies are `to authenticated`, use `(select auth.uid())`, and check `business_id in (select m.business_id from public.business_members m where m.user_id = (select auth.uid()))`. The `business_members` SELECT policy reads only its own `user_id`, so this never recurses. No helper function for tenant tables.
2. **One definer function, for the bootstrap only.** The membership INSERT policy must read `businesses` (was it created by the caller?), and the `businesses` SELECT policy must read `business_members`: that is the cycle. `private.is_business_member(uuid)` (`SECURITY DEFINER`, `search_path = ''`, schema `private`, EXECUTE for `authenticated` only) answers "is the caller a member of this business" and is used in `businesses_select` only. A test plants a same-named temp table and shows it is not read.
3. **`created_by`.** `businesses.created_by` defaults to `auth.uid()` (no foreign key: deleting a user does not delete or block the business). `businesses_select` also admits `created_by = auth.uid()`, so the creator sees the row the membership insert checks. `business_members_insert` allows only: `user_id` is the caller, role `owner`, business created by the caller. Nobody can add themselves to another's business.
4. **No UPDATE or DELETE** grant or policy on either table in M0: "permission denied" for everyone. The task that adds such a path adds its grant and policy.
5. **Authorize by `auth.uid()` only**, never by the `email` or `phone` claim (S6). A future invitation is matched by a server-issued token.
6. **Roles.** `identity.businesses.require_role(session, business_id, allowed)` returns the caller's membership. Not a member: 404 `not_found` (never says the business exists). A member with a role outside `allowed`: 403 `forbidden`. No role hierarchy: the caller lists every allowed role.
7. **Statement timeout.** The context statement also sets `statement_timeout` to 8 s, transaction-local; a cancelled statement is a 503 `database_unavailable`.

## Consequences

Good:

- Every later tenant table gets membership isolation from one line of SQL and no function.
- A forgotten context is still a permission error (ADR-017).
- Measured policy cost (below the 5 ms threshold): with 1,000 businesses and 2,000 memberships, a member of 20, pool of one, 200 runs each on macOS arm64 with Docker Desktop, medians over a bare `select 1` (about 1.4 ms) were +0.27 to +0.30 ms for the list and +0.50 to +0.54 ms for one business (three runs).

Bad:

- One definer function exists, contrary to the first draft of this decision. Reviewers must keep it narrow.
- The creator of a business can read it and could re-add themselves as `owner` after being removed. Harmless while M0 has no member removal; WS-6 must close it.
- `businesses` has `id`, not `business_id`; T009's schema self-check must treat it as tenant data by name.

## Alternatives considered

- **Only plain subqueries.** Tried first: it fails with 42P17 (see Decision 2).
- **A helper in every policy** (the earlier recommendation). Adds a definer function per use and a call per row for no gain on a simple lookup.
- **A composite foreign key to `(id, created_by)` on the members table.** Avoids any function but adds a duplicate column and changes the refusal for a missing business to 23503.

## Revisit when

Member removal or invitations arrive (WS-6), or a measured policy cost passes 5 ms.
