# Google Calendar API (OAuth, free/busy, event creation, sync)

Last verified: 2026-11-27

## Use this when
Implementing the salon owner's Google Calendar connection (OAuth, availability lookup, booking, change sync) in the FastAPI backend.

## Verified facts
- Calendar scopes (all prefixed `https://www.googleapis.com/auth/`): `calendar`, `calendar.readonly`, `calendar.freebusy`, `calendar.events`, `calendar.events.readonly`, `calendar.events.owned`, `calendar.events.owned.readonly`, `calendar.events.freebusy`, `calendar.events.public.readonly`, `calendar.settings.readonly`, `calendar.app.created`, `calendar.calendarlist(.readonly)`, `calendar.calendars(.readonly)`, `calendar.acls(.readonly)`, plus add-on scopes. [Calendar auth](https://developers.google.com/workspace/calendar/api/auth)
- `calendar.freebusy`: "View your availability in your calendars". `calendar.events.freebusy` exists: "View availability on accessible calendars". `calendar.app.created`: create secondary calendars and manage events on them. `calendar.events.owned`: view/create/change/delete events on calendars you own. [Scopes](https://developers.google.com/identity/protocols/oauth2/scopes)
- freeBusy.query accepts any ONE of: `calendar.readonly`, `calendar`, `calendar.events.freebusy`, `calendar.freebusy`. [freebusy.query](https://developers.google.com/workspace/calendar/api/v3/reference/freebusy/query)
- events.insert accepts any ONE of: `calendar`, `calendar.events`, `calendar.app.created`, `calendar.events.owned`. [events.insert](https://developers.google.com/workspace/calendar/api/v3/reference/events/insert)
- Minimum pair covering both calls with existing (primary) calendar: `calendar.events.freebusy` (or `calendar.freebusy`) + `calendar.events.owned`. Single-scope alternative: `calendar.events` does NOT permit freebusy.query, so it needs a second scope too. (Derived from the two scope lists above.)
- freeBusy request: `POST https://www.googleapis.com/calendar/v3/freeBusy`; body `timeMin`, `timeMax` (RFC3339), `timeZone` (default UTC), `groupExpansionMax` (max 100), `calendarExpansionMax` (max 50), `items[].id`. Response: `calendars.{id}.busy[] {start (inclusive), end (exclusive)}` and per-calendar `errors[]`. [freebusy.query](https://developers.google.com/workspace/calendar/api/v3/reference/freebusy/query)
- events.insert: required body `start` and `end`; `dateTime` is RFC3339 and needs a UTC offset unless `timeZone` (IANA name) is set; `timeZone` is required for recurring events; `end` is exclusive. [events.insert](https://developers.google.com/workspace/calendar/api/v3/reference/events/insert)
- events.insert params: `sendUpdates` = `all` | `externalOnly` | `none`; `conferenceDataVersion` 0 (default, ignores conferenceData) or 1; `attendees[].email` required (RFC 5322); service accounts need domain-wide delegation to populate attendees. [events.insert](https://developers.google.com/workspace/calendar/api/v3/reference/events/insert)
- Client-supplied event `id`: lowercase a-v and 0-9 only, length 5-1024, unique per calendar; optional; set only at insert (not on update); either `id` or `iCalUID`, not both. [events.insert](https://developers.google.com/workspace/calendar/api/v3/reference/events/insert), [create events](https://developers.google.com/workspace/calendar/api/guides/create-events)
- Duplicate id returns `409 duplicate` ("ID you're creating already exists"). [Errors](https://developers.google.com/workspace/calendar/api/guides/errors)
- Client-chosen ids are documented as a way to avoid duplicate events if the insert succeeded server-side but the client saw a failure. [create events](https://developers.google.com/workspace/calendar/api/guides/create-events)
- Quota: 10,000 requests/min per project; 600 requests/min per user per project; sliding 1-minute window. Rate limiting returns 403 or 429. Use truncated exponential backoff (2^n s + up to 1 s jitter, cap 32-64 s); prefer push over polling. [Quota](https://developers.google.com/workspace/calendar/api/guides/quota)
- Error reasons: 403/429 `rateLimitExceeded`, 403 `userRateLimitExceeded`; both retried with backoff. 410 for invalid `syncToken` (`fullSyncRequired`) or `updatedMin` too old: clear local data and full re-sync. [Errors](https://developers.google.com/workspace/calendar/api/guides/errors)
- events.watch: `POST .../calendars/{calendarId}/events/watch`, body `id` (unique, max 64 chars), `type: web_hook`, HTTPS `address`, optional `token` (max 256), optional `expiration` (ms epoch). Valid, trusted SSL cert required (self-signed rejected). Channels are not auto-renewed: call watch again with a new id before expiry. Notifications have no body (headers `X-Goog-Resource-State` sync/exists, etc.); you must re-list. A `sync` message arrives on creation. [Push](https://developers.google.com/workspace/calendar/api/guides/push)
- Incremental sync: full list, store `nextSyncToken` (last page only), then pass `syncToken`; deleted items are included; use identical query params each time; disallowed params give 400. [Sync](https://developers.google.com/workspace/calendar/api/guides/sync)
- Refresh token: `access_type=offline`; returned only on first authorization; to get a new one send `prompt=consent` or have the user revoke. `invalid_grant` means expired/invalidated; re-authenticate. [Web server OAuth](https://developers.google.com/identity/protocols/oauth2/web-server)
- Redirect URIs must be HTTPS except localhost, which is exempt (e.g. `http://localhost:8080`); must match registered URI exactly or `redirect_uri_mismatch`. [Web server OAuth](https://developers.google.com/identity/protocols/oauth2/web-server)
- Refresh tokens die on: 6 months unused, user revocation, per-client limit of 100 tokens per account (oldest silently invalidated), admin restriction (`admin_policy_enforced`), GCP session control. External app in Testing status: refresh tokens expire after 7 days (not for only openid/email/profile scopes). [Token expiration](https://developers.google.com/identity/protocols/oauth2#expiration)
- Testing status: max 100 test users added on consent screen; unverified/test-access warning shown; authorizations expire after 7 days. In production: any account can authorize, but unapproved sensitive/restricted scopes show an "Unverified apps" warning and are capped at 100 new users total for the project's lifetime (cannot be reset). [Publishing status](https://support.google.com/cloud/answer/15549945)
- Sensitive scopes need Google verification before public release (exceptions: personal use, dev/testing projects, internal-only); reading Calendar events is given as a sensitive-scope example; review takes up to ~10 days (brand verification, scope justification, demo video). [Sensitive scope verification](https://developers.google.com/identity/protocols/oauth2/production-readiness/sensitive-scope-verification)
- Restricted scopes require an annual third-party security assessment if data is stored/transmitted on servers; sensitive scopes do not. [Restricted scope verification](https://developers.google.com/identity/protocols/oauth2/production-readiness/restricted-scope-verification)

## Recommended approach for this project
- Request `calendar.events.freebusy` + `calendar.events.owned` (or `calendar.freebusy` + `calendar.events`); avoid full `calendar`. Use `primary` as calendarId.
- Keep scopes minimal and request incrementally; store refresh token encrypted per salon; use `access_type=offline` + `prompt=consent` on connect.
- Dev: Cloud project, External, Testing status, add owner/test emails (max 100), redirect `http://localhost:8000/...`. Expect to re-connect every 7 days until the app is published/verified.
- Book with a deterministic client id (e.g. base32hex-lowercase of a hash of salon+slot+customer); treat 409 as "already booked by us" after a get.
- Always send IANA `timeZone` (e.g. `Asia/Jerusalem`) on start/end; re-check availability via freeBusy immediately before insert.
- Use `sendUpdates=none` unless the customer's email is attached and an invite is wanted.
- For change detection, start with polling + `syncToken` (works on localhost); add events.watch only when a public HTTPS URL exists.
- Wrap calls with exponential backoff on 403/429 rate-limit reasons and handle `invalid_grant` by flagging the salon as "needs reconnect".

## Gotchas
- Testing-mode refresh tokens die after 7 days; this looks like random `invalid_grant` in dev.
- Only the first consent returns a refresh_token; losing it requires `prompt=consent`.
- Unverified-app user cap is lifetime per project; do not burn it on test users in a production project.
- freeBusy only reports busy; set `timeZone` on the request or responses are UTC. busy `end` is exclusive.
- `sendUpdates` defaults to no notifications; `none` may stop events syncing for external attendees (per docs).
- Watch channels expire silently; push notifications carry no body and need a re-list.
- Id collisions "may not be detected at creation time" per the insert reference; still handle 409 and verify with a get.
- `conferenceData` creation is asynchronous (pending, then success) and needs `conferenceDataVersion=1`.

## Cost
- Calendar API Standard Tier: enabled by default, no cost, "never produces charges on a Google Cloud bill". A Scaled Tier with charges begins 2027-04-01 only above 1,000,000 HTTP 2xx responses/day for a linked billing account. [Quota](https://developers.google.com/workspace/calendar/api/guides/quota)
- Sensitive-scope verification: no fee mentioned on pages read. Restricted-scope security assessment: Google charges no fee; assessor cost agreed with developer. [FAQ](https://support.google.com/cloud/answer/13463817)

## Not verified
- Exact sensitive/restricted classification of each Calendar scope (`calendar.freebusy`, `calendar.events.freebusy`, `calendar.events.owned`, `calendar.app.created`, `calendar.calendarlist.readonly`): no page opened lists it per scope. Only "reading Calendar events" is cited as sensitive. Whether any Calendar scope is restricted (security assessment) was NOT confirmed; check the Cloud Console Data Access page or the OAuth API Verification FAQ.
- Whether `calendar.freebusy` / `calendar.events.freebusy` is non-sensitive.
- Whether events.watch works against localhost (docs only require trusted HTTPS; use a tunnel such as ngrok, untested).
- Default events.watch channel lifetime (docs give none).
- Daily per-user Calendar API quota (only per-minute figures found; the 5,000/day cap seen applies to Calendar MCP server).
- Unverified-app screen behavior and duration of production verification for this specific app.
- DST/recurring-event behavior details (only the `timeZone` required-for-recurring rule was read).
- Final ~13k characters of the web-server OAuth page were not read.

## Links
- https://developers.google.com/workspace/calendar/api/auth
- https://developers.google.com/identity/protocols/oauth2/scopes
- https://developers.google.com/workspace/calendar/api/v3/reference/freebusy/query
- https://developers.google.com/workspace/calendar/api/v3/reference/events/insert
- https://developers.google.com/workspace/calendar/api/guides/create-events
- https://developers.google.com/workspace/calendar/api/guides/quota
- https://developers.google.com/workspace/calendar/api/guides/errors
- https://developers.google.com/workspace/calendar/api/guides/push
- https://developers.google.com/workspace/calendar/api/guides/sync
- https://developers.google.com/identity/protocols/oauth2/web-server
- https://developers.google.com/identity/protocols/oauth2#expiration
- https://support.google.com/cloud/answer/15549945
- https://developers.google.com/identity/protocols/oauth2/production-readiness/sensitive-scope-verification
- https://developers.google.com/identity/protocols/oauth2/production-readiness/restricted-scope-verification
- https://support.google.com/cloud/answer/13463817
