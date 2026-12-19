# ADR-033: Connection credentials at rest: AES-256-GCM in `core`, bound to their row, one key per machine

## Status

Accepted, 12 December 2026 (written at T303 step 1; accepted when T303 merged; checked against the build at T303 step 5). The scheme ADR-031 decision 2 points to for T318's
WhatsApp token. ADR-028 decision 5 kept no Google token; this ADR is where one is kept.

T043, 18 December 2026 (ADR-044), the "Revisit when" line's "T043 changes who can reach the job role's rows" is answered, and the sealed WhatsApp token's reach changes. The job role no longer has any table read of `channel_credentials`: the policy `channel_credentials_select_job` is dropped and the SELECT revoked. The worker's one path is `private.job_channel_token(business, connection, purpose)`, a definer function returning the sealed token (key id, nonce, ciphertext) only for the business in the job's own scope; any other business, no scope or a stale marker returns no row (ADR-044 D7, owner, 2026-12-18, against the brief's recommendation to record the residual). Under ADR-020 Decision 6, code on the worker login that names business B and sets B's marker still gets B's ciphertext, so the per-business reach is the same; what is removed is the table read, and what protects a stolen worker login is the key, which the live listener does not hold (under `make start` and in e2e the one API process holds the worker login and the key together, so there the key protects nothing from D6; ADR-044 D2). `integration_credentials` (Google) is unchanged and is a candidate for the same treatment. Decision text is not edited.

## Context

T303 keeps the first secret in the database: a Google refresh token that lets the API and the worker reach a business's
calendar for months (7 days in Testing). The PKCE verifier of a pending connect attempt must also survive between two
requests. T318 will keep a WhatsApp access token the same way. Postgres is reachable through PostgREST (`public` is
exposed) and backed up as a whole, and RLS is our only fence between tenants, so a plain token in a row would be one
policy mistake away from another tenant, and readable by anyone with a dump. There is no KMS or secret manager before
Phase 4 (ADR-002); the local stack keeps its own secrets in `~/.config/aibos/` (T020). `cryptography` is already in
`uv.lock` (50.0.2), only as a transitive dependency.

## Decision

1. **Where.** `aibos_api.core.credentials`, importing no module (contract "core imports no module"), so `integrations`
   (T303) and `channels` (T318) use one scheme. It seals and opens bytes; the caller owns the table and the row.
2. **Cipher.** AES-256-GCM (`cryptography.hazmat.primitives.ciphers.aead.AESGCM`), a fresh random 96-bit nonce per seal,
   the 128-bit tag kept with the ciphertext. `cryptography` is declared directly in `apps/api/pyproject.toml`.
3. **Bound to its row.** The associated data is the canonical text `aibos-credential/v1|<business_id>|<connection_id>|
   <purpose>` (lower-case UUIDs; purpose a fixed name such as `google_calendar.refresh_token` or
   `google_calendar.pkce_verifier`; for an attempt the attempt's id stands for the connection). A ciphertext copied to
   another business, connection or purpose fails its tag and does not open.
4. **What a row stores.** `key_id` (text), `nonce` (12 bytes) and `ciphertext` (with its tag), in
   `integration_credentials` (one row per connection and purpose) and, for the PKCE verifier, in the three `verifier_*`
   columns of `integration_connect_attempts`. Nothing derived from the secret (no hash, prefix or length) and no plain
   copy anywhere. Both tables are readable only by owner and administrator members and the job principal (the policies
   say so; a viewer does not even get the ciphertext).
5. **The key.** `CONNECTION_CREDENTIALS_KEY` holds one or two entries `<key_id>:<32 bytes, base64url>`, comma-separated:
   the first is the current key (seals and opens), the optional second the previous key (opens only). One variable,
   so no second setting. A value that does not parse stops the settings from loading, naming the variable, never the
   value. Read as a `SecretStr` by the API and the worker.
6. **Made once by `make up`.** `scripts/stack.sh up` creates `~/.config/aibos/credentials-<project_id>.env` (mode 600 in
   the existing mode-700 directory, the T020 checks) with one fresh key (`k<8 hex>:<43 base64url characters>`) only if the file is missing, never rewrites it,
   and writes the variable into the checkout's root `.env` like the four stack values, masked in every output. Its own
   file, so the stack secrets file and its strict checks are unchanged and an existing machine gains a key without a
   reset. A malformed or unsafe file stops `make up` with the fix named; `make status` only warns (`creds` line). Every worktree that runs `make up` gets the same key, so both processes of every checkout open the same rows.
7. **Never shown.** No key, plain secret, nonce or ciphertext in an API answer (no OpenAPI field), a log line, an error
   text, an audit payload, a job payload or a command line. Errors carry a code only.
8. **When it cannot open.** No key configured: sealing is refused with `not_configured` and the screen says "not set up
   on this machine" (connecting is not offered). A key id that is not configured, or a tag that fails: `unreadable`;
   the caller marks the connection `needs_reconnect` and goes on. Never a crash and never a retry loop.
9. **Rotation (procedure now, command later).** Put a new key first and the old one second, restart the API and the
   worker, re-seal every row under the new key id, then drop the old entry. The re-seal command waits (`BEFORE_PILOT`);
   until it exists a row left under a dropped key becomes `needs_reconnect` and the owner reconnects.
10. **Scope.** Secrets that belong to one business's connection. Platform secrets (the Google client secret, Meta's app
    secret) stay settings (ADR-031 decision 2).

## Consequences

Good:

- A dump, a PostgREST leak or a wrong policy exposes ciphertext only; a row moved between tenants does not open.
- One small module and one dependency we already ship; T318 reuses it unchanged.

Bad:

- Anyone with the machine's `.env` or `~/.config/aibos/` and the database can open every secret: the key protects
  against the database alone, not against the host. Accepted locally; hosted needs a KMS (Revisit).
- Losing the key file loses every connection (each becomes `needs_reconnect`); there is no recovery by design.
- Two keys at most; a rotation without the re-seal command costs reconnects.

## Alternatives considered

- **pgcrypto / pgsodium / Supabase Vault.** The key or the decrypting function lives in the database, so a SQL path (and
  the statement log, for pgcrypto's key argument) reaches the secret, and who may decrypt becomes one more grant to get
  right beside RLS. Not checked further: the database-only threat is the one we want covered.
- **Fernet.** AES-128-CBC with HMAC and no associated data: a ciphertext would open on any row.
- **Envelope keys per business.** Right for hosting with a KMS; with no KMS before Phase 4 it adds parts and no safety.
- **No storage (reconnect every time).** The worker books with no owner present; it needs a stored refresh token.

## Revisit when

Phase 4 hosting (the key moves to a secret manager or KMS, envelope encryption per business); the first real rotation
(build the re-seal command); a secret that is not a connection's; or T043 changes who can reach the job role's rows.

## Note, 2026-12-16 (T457: the card token)

The same sealing keeps the payment provider's card token (ADR-041): purpose `billing.card_token`, bound to the business and
the card row's id, in `billing_payment_methods` (`key_id`, `nonce`, `ciphertext`). The token is opened only by the charge
job, in memory, for the one provider call. A machine with no key cannot save a card and does not try to charge (the attempt
is skipped, not counted against the customer); a key or row that does not open is recorded as a failed attempt
(`payment_method_unreadable`).

## Note, 2026-12-17 (T318: the WhatsApp token)

The same sealing keeps the owner's Meta access token: purpose `whatsapp.access_token`, bound to the business and the connection's
id, in `channel_credentials` (`key_id`, `nonce`, `ciphertext`, deleted with the connection). Owner and administrator members
read and write it; the job principal may only SELECT it (the residual of ADR-020, as for the calendar's token), and the worker
opens it per send, in memory, never cached across turns, never in a job payload, log, error or audit row. The webhook path never
reads it. Connecting stores it only after Meta answered for that number with that token. "ניתוק" deletes the row but does not
revoke the token at Meta (no call exists); the card says to delete it there.
