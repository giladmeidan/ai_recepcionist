# Google Calendar API (OAuth, free/busy, event creation, sync)

Last verified: 2026-12-18 (T331 step 1: events.delete, events.get on cancelled events, events.list; 2026-12-12 T303 step 1: scopes, PKCE, token, refresh, revoke, granular consent, insert id, `sendUpdates`, ID token; first pass 2026-11-27)

## Use this when
Implementing the salon owner's Google Calendar connection (OAuth, availability lookup, booking, change sync) in the FastAPI backend.

## Verified facts
- Calendar scopes (all prefixed `https://www.googleapis.com/auth/`): `calendar`, `calendar.readonly`, `calendar.freebusy`, `calendar.events`, `calendar.events.readonly`, `calendar.events.owned`, `calendar.events.owned.readonly`, `calendar.events.freebusy`, `calendar.events.public.readonly`, `calendar.settings.readonly`, `calendar.app.created`, `calendar.calendarlist(.readonly)`, `calendar.calendars(.readonly)`, `calendar.acls(.readonly)`, plus add-on scopes. [Calendar auth](https://developers.google.com/workspace/calendar/api/auth)
- `calendar.freebusy`: "View your availability in your calendars". `calendar.events.freebusy` exists: "View availability on accessible calendars". `calendar.app.created`: create secondary calendars and manage events on them. `calendar.events.owned`: view/create/change/delete events on calendars you own. [Scopes](https://developers.google.com/identity/protocols/oauth2/scopes)
- freeBusy.query accepts any ONE of: `calendar.readonly`, `calendar`, `calendar.events.freebusy`, `calendar.freebusy`. [freebusy.query](https://developers.google.com/workspace/calendar/api/v3/reference/freebusy/query)
- events.insert accepts any ONE of: `calendar`, `calendar.events`, `calendar.app.created`, `calendar.events.owned`. [events.insert](https://developers.google.com/workspace/calendar/api/v3/reference/events/insert)
- events.get accepts nine scopes, among them both `calendar.events.freebusy` and `calendar.events.owned`. [events.get](https://developers.google.com/workspace/calendar/api/v3/reference/events/get) (verified 2026-12-12; the discovery document https://www.googleapis.com/discovery/v1/apis/calendar/v3/rest gives the same lists for all three methods)
- Minimum pair covering both calls with existing (primary) calendar: `calendar.events.freebusy` (or `calendar.freebusy`) + `calendar.events.owned`. Single-scope alternative: `calendar.events` does NOT permit freebusy.query, so it needs a second scope too. (Derived from the two scope lists above.)
- freeBusy request: `POST https://www.googleapis.com/calendar/v3/freeBusy`; body `timeMin`, `timeMax` (RFC3339), `timeZone` (default UTC), `groupExpansionMax` (max 100), `calendarExpansionMax` (max 50), `items[].id`. Response: `calendars.{id}.busy[] {start (inclusive), end (exclusive)}` and per-calendar `errors[]`. [freebusy.query](https://developers.google.com/workspace/calendar/api/v3/reference/freebusy/query)
- events.insert: required body `start` and `end`; `dateTime` is RFC3339 and needs a UTC offset unless `timeZone` (IANA name) is set; `timeZone` is required for recurring events; `end` is exclusive. [events.insert](https://developers.google.com/workspace/calendar/api/v3/reference/events/insert)
- events.insert params: `sendUpdates` = `all` | `externalOnly` | `none`, default `externalOnly`; `conferenceDataVersion` 0 (default, ignores conferenceData) or 1; `attendees[].email` required (RFC 5322); service accounts need domain-wide delegation to populate attendees. [events.insert](https://developers.google.com/workspace/calendar/api/v3/reference/events/insert)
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

## OAuth for the calendar connection (verified 2026-12-12, T303)
- Scope texts on the Calendar auth page: `calendar.events.freebusy` "See the availability on Google calendars you have access to"; `calendar.events.owned` "See, create, change, and delete events on Google calendars you own". freeBusy.query does NOT accept `.owned` and events.insert does NOT accept `.freebusy`, so both are needed; events.get takes either. [Calendar auth](https://developers.google.com/workspace/calendar/api/auth)
- PKCE: Google's discovery document lists `code_challenge_methods_supported: ["plain","S256"]` and token auth `client_secret_post`, `client_secret_basic`. [openid-configuration](https://accounts.google.com/.well-known/openid-configuration). The parameters (`code_challenge`, `code_challenge_method`, `code_verifier`, 43-128 unreserved characters; method defaults to `plain` when omitted, so always send `S256`) are documented only on the installed-app page. [Native apps](https://developers.google.com/identity/protocols/oauth2/native-app). The web-server page does not mention PKCE at all. [Web server](https://developers.google.com/identity/protocols/oauth2/web-server)
- Token answer to the code exchange: `access_token`, `expires_in`, `refresh_token` (only with `access_type=offline`, and only on the first authorization unless `prompt=consent`), `scope` (space-delimited, the scopes granted), `token_type` (`Bearer`), `id_token` (with `openid`); ignore unknown fields. [Web server](https://developers.google.com/identity/protocols/oauth2/web-server), [OpenID Connect](https://developers.google.com/identity/openid-connect/openid-connect)
- Refresh (`grant_type=refresh_token`, `client_id`, `client_secret`, `refresh_token`, form-encoded POST to `https://oauth2.googleapis.com/token`): the sample answer has `access_token`, `expires_in`, `scope`, `token_type` and NO new `refresh_token`: the stored one keeps working. [Web server](https://developers.google.com/identity/protocols/oauth2/web-server)
- Granular consent: the user can untick scopes; "your app should always check which scopes were granted" (the sample reads the token answer's `scope`). A request with one non-sign-in scope is all or nothing; ours has two, so it can come back partial. [Granular permissions](https://developers.google.com/identity/protocols/oauth2/resources/granular-permissions)
- Revoke: `POST https://oauth2.googleapis.com/revoke`, `Content-Type: application/x-www-form-urlencoded`, `token=<access or refresh token>`; 200 success, 400 with an error code; revoking an access token also revokes its refresh token; "revocation removes all OAuth 2.0 scopes previously granted to a project" and invalidates tokens for every client of the project; it may take some time to take full effect. [Web server, revoking](https://developers.google.com/identity/protocols/oauth2/web-server)
- `invalid_grant`: a bad or malformed code, or a refresh token that expired or was invalidated; re-authenticate (persistent: account deleted or disabled). A bad `code_verifier` also gives `invalid_grant` (native-app page). [Web server](https://developers.google.com/identity/protocols/oauth2/web-server)
- Refresh tokens of an External app in Testing expire after 7 days, unless the only scopes are name, email, profile (or their OpenID forms): calendar scopes are not exempt. Other ends: revoked, unused 6 months, over 100 refresh tokens per account per client (the oldest silently dropped), admin policy. [Expiration](https://developers.google.com/identity/protocols/oauth2#expiration), [Publishing status](https://support.google.com/cloud/answer/15549945)
- Redirect URI rules: HTTPS except localhost URIs "including localhost IP address URIs"; "Hosts cannot be raw IP addresses. Localhost IP addresses are exempted from this rule"; exact match (scheme, case, trailing slash) or `redirect_uri_mismatch`; no wildcards, fragments or userinfo. [Web server, redirect URI validation](https://developers.google.com/identity/protocols/oauth2/web-server)
- ID token: `email` and `email_verified` are claims only when the `email` scope is asked; `sub` is the stable key, not the address. An ID token received straight from the token endpoint over HTTPS, with the client secret, can be trusted without checking its signature; anything that passes it on must not. Userinfo is optional. [OpenID Connect](https://developers.google.com/identity/openid-connect/openid-connect)
- Rate limits: 403 and 429 `rateLimitExceeded` are handled the same, with exponential backoff; 403 `userRateLimitExceeded` is a Console limit. The quota page names the reason `usageLimits` for over-quota answers. [Errors](https://developers.google.com/workspace/calendar/api/guides/errors), [Quota](https://developers.google.com/workspace/calendar/api/guides/quota)

## Deleting an event (verified 2026-12-18, T331)
- `events.delete`: `DELETE https://www.googleapis.com/calendar/v3/calendars/{calendarId}/events/{eventId}` (`primary` for the logged-in user's primary calendar); no request body; success "returns an empty response body" (the page does not give the status code; we accept 200 and 204). [events.delete](https://developers.google.com/workspace/calendar/api/v3/reference/events/delete)
- Scopes: any ONE of `calendar`, `calendar.events`, `calendar.app.created`, `calendar.events.owned`. So `calendar.events.owned`, which we already ask for, covers delete: no new scope, an old connection needs no reconnect. [events.delete](https://developers.google.com/workspace/calendar/api/v3/reference/events/delete)
- Query `sendUpdates` = `all` | `externalOnly` | `none` ("which guests receive deletion notifications"), default `externalOnly`; send `none` explicitly. `sendNotifications` is deprecated ("some emails might still be sent even if you set the value to false"): do not use it. [events.delete](https://developers.google.com/workspace/calendar/api/v3/reference/events/delete)
- Errors: the delete page lists none. The errors guide: 404 "The specified resource was not found" (the id never existed, or the user cannot access the calendar); 410 is documented for an invalid `syncToken` or `updatedMin`, and also when a request deletes an event that was already deleted ("For already deleted events, no further action is necessary"). So both 404 and 410 on a delete mean "gone": same end state, treated as `False`, not an error. [Errors](https://developers.google.com/workspace/calendar/api/guides/errors)
- A deleted event is kept as a resource with `status: "cancelled"`; for a non-recurring event the resource says cancelled events "represent deleted events" and: "The get method always returns them". So `events.get` of a deleted id is a 200 with `status: cancelled` (not a 404), and the adapter must treat that as "no event" (it does). [Events resource](https://developers.google.com/workspace/calendar/api/v3/reference/events)
- `events.list` is NOT used for the reconciler. It has no filter by event id (the closest is `iCalUID`, "to search for an event by its iCalendar ID"), `privateExtendedProperty` and `sharedExtendedProperty` match custom properties only, and nothing says which app created an event; `showDeleted` (default false) controls cancelled events. Our event ids carry no marker (52 base32hex characters, any app's shape), so a list cannot tell our events from the owner's: the reconciler reads only the id its own claim row proves (`get_event(event_id_from_key(key))`). [events.list](https://developers.google.com/workspace/calendar/api/v3/reference/events/list)
- Not verified: whether `events.insert` with the id of a DELETED event answers 409 (the Events resource says only that the id "must be unique per calendar" and that collisions may not be detected at creation). The fake answers 409; a same-key retry after a removal is therefore `calendar_unavailable` (T331 residual).

## Recommended approach for this project
- Request `calendar.events.freebusy` + `calendar.events.owned` (or `calendar.freebusy` + `calendar.events`); avoid full `calendar`. Use `primary` as calendarId.
- Keep scopes minimal and request incrementally; store refresh token encrypted per salon; use `access_type=offline` + `prompt=consent` on connect.
- Dev: Cloud project, External, Testing status, add owner/test emails (max 100), redirect `http://127.0.0.1:3000/auth/google-calendar` (T303, ADR-034: the web app, on the address `make start` serves; a localhost IP is exempt from the HTTPS rule). Expect to re-connect every 7 days until the app is published/verified.
- PKCE S256 together with `client_secret` on a Web client (ADR-034): the server advertises S256, but no Google page documents PKCE for a Web client; the first real connect (T303 criterion 16) is the proof. If Google refuses it, drop PKCE; `state` and the client secret remain.
- Check the token answer's `scope` for the two calendar scopes only (sign-in scopes may come back spelled as `https://www.googleapis.com/auth/userinfo.email`); keep the stored refresh token (a refresh returns none). Never revoke an old token on reconnect: a revoke drops every grant of the project for that user, the new one included.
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
- `sendUpdates` defaults to `externalOnly` (verified 2026-12-12; the first pass said "no notifications", wrong): always send `none` explicitly. `none` may stop events syncing for external attendees (per docs).
- Watch channels expire silently; push notifications carry no body and need a re-list.
- Id collisions "may not be detected at creation time" per the insert reference; still handle 409 and verify with a get.
- `conferenceData` creation is asynchronous (pending, then success) and needs `conferenceDataVersion=1`.

## Cost
- Calendar API Standard Tier: enabled by default, no cost, "never produces charges on a Google Cloud bill". A Scaled Tier with charges begins 2027-04-01 only above 1,000,000 HTTP 2xx responses/day for a linked billing account. [Quota](https://developers.google.com/workspace/calendar/api/guides/quota)
- Sensitive-scope verification: no fee mentioned on pages read. Restricted-scope security assessment: Google charges no fee; assessor cost agreed with developer. [FAQ](https://support.google.com/cloud/answer/13463817)

## Not verified
- PKCE with a Web (confidential) client together with `client_secret`: advertised by the discovery document, not documented for the web-server flow (2026-12-12).
- That "calendars you own" (`calendar.events.owned`) includes `primary`: not stated; inferred (the primary calendar is the user's own).
- The HTTP status of `invalid_grant` (400 per RFC 6749; no Google page read states it) and how the token answer spells sign-in scopes (`email` vs `https://www.googleapis.com/auth/userinfo.email`).
- Exact sensitive/restricted classification of each Calendar scope (re-checked 2026-12-12: neither the Calendar auth page nor the scopes page marks it; the Console's Data Access screen shows it) (`calendar.freebusy`, `calendar.events.freebusy`, `calendar.events.owned`, `calendar.app.created`, `calendar.calendarlist.readonly`): no page opened lists it per scope. Only "reading Calendar events" is cited as sensitive. Whether any Calendar scope is restricted (security assessment) was NOT confirmed; check the Cloud Console Data Access page or the OAuth API Verification FAQ.
- Whether `calendar.freebusy` / `calendar.events.freebusy` is non-sensitive.
- Whether events.watch works against localhost (docs only require trusted HTTPS; use a tunnel such as ngrok, untested).
- Default events.watch channel lifetime (docs give none).
- Daily per-user Calendar API quota (only per-minute figures found; the 5,000/day cap seen applies to Calendar MCP server).
- Unverified-app screen behavior and duration of production verification for this specific app.
- DST/recurring-event behavior details (only the `timeZone` required-for-recurring rule was read).

## Links
- https://accounts.google.com/.well-known/openid-configuration
- https://developers.google.com/identity/protocols/oauth2/native-app
- https://developers.google.com/identity/protocols/oauth2/resources/granular-permissions
- https://developers.google.com/identity/openid-connect/openid-connect
- https://developers.google.com/workspace/calendar/api/v3/reference/events/get
- https://developers.google.com/workspace/calendar/api/v3/reference/events/delete
- https://developers.google.com/workspace/calendar/api/v3/reference/events/list
- https://developers.google.com/workspace/calendar/api/v3/reference/events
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
