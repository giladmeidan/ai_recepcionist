# ADR-027: Website reading: a guarded fetcher in the worker, no original kept, a stalled-job sweep

## Status

Accepted, 7 December 2026 (approved with the T207 brief, decisions 1 to 6; the owner's yes of 2026-12-07 to the job
role's second set of grants, residual accepted until T043). Builds on ADR-016, ADR-018, ADR-020 and ADR-026. Dated
notes in ADR-016, 020 and 026 point here; no Decision text of them is edited.

T043, 18 December 2026 (ADR-044), decision 4's residual, "until T043", is answered by ADR-020's note of the same date: the API login can no longer become the job role. The grants of this ADR are unchanged; the worker login's residual stays (ADR-044 D6).

## Context

The owner gives the address of their website and suggestions come out of it (product plan KA-1, KA-2). That is the
first time the platform fetches an address a person typed: untrusted network I/O that can run a minute, that can be
pointed at our own network (SSRF), and whose text is data and never instructions. It also needs the job role to
write pages, and it showed that a worker killed in the middle of a job leaves that job `doing` for ever (T066,
BEFORE_PILOT), which a minute-long reading makes likely.

## Decision

1. **Read in the worker, never in the request.** Route `POST /v1/businesses/{id}/sources/website` stores the source
   (`kind` `website`, `name` the host, `address`) and the `knowledge_source.added` event and enqueues
   `sources.read_website` in one transaction (ADR-026 decision 1). The job's payload holds the source id and the time
   zone, never the address (the library logs a job's arguments).
2. **The guard is in the adapter, at connect.** `FetchPort` (`core/fetch.py`) has a guarded adapter that resolves a
   name once, refuses any non-public address (loopback, private, link-local, CGNAT, multicast, mapped, NAT64, 6to4,
   `fec0::/10`) and connects to the address it checked; it ignores proxy variables, cookies and keep-alive and takes
   no parameter that widens the rule. The crawler's scope rules (this host and its `www.` twin, 20 pages, 60,000
   characters, 60 s, robots.txt through the port) are a second, separate check. One fetcher is made and closed per
   attempt, also on failure. **What a reading asks the site is bounded by count as well as time:** the 20 pages are
   20 pages *fetched* (a page that fails, redirects away or has no text counts), and a reading makes at most 60
   requests in all, `robots.txt` and every redirect hop included; the rest is `pages_not_read`. A page address is at
   most 2,000 characters once quoted (a longer link is skipped and counted, never stored). `robots.txt` rules are
   matched without a regular expression (a hostile rule meeting a long path must not hold the worker's event loop
   for every business), after rule and path are percent-encoded the same way (RFC 9309 section 2.2.2), and a
   redirect of `robots.txt` inside the site is followed.
3. **No original is kept for a website.** The page text with its URL (`documents.page_url`) is the provenance.
   Keeping the HTML in Storage needs a job principal for Storage; a job has no user token and a service key breaks
   invariant 3.
4. **The job's second set of writes** (owner, 2026-12-07; ADR-020 decision 6): INSERT of `business_id, source_id,
   position, page_url, text` on `documents` and UPDATE of `pages, characters, pages_without_text, pages_not_read,
   suggested_kinds` on `knowledge_sources`, each under the one policy shape of ADR-020 decision 2. Still no UPDATE or
   DELETE of a document, no INSERT or DELETE of a source. The residual grows by exactly this until T043.
5. **Pages and counts in one side transaction**, before any model call: a rolled-back attempt keeps them and the next
   attempt fetches nothing. A site that cannot be read is a code on the source (`website_unreachable`,
   `blocked_address`, `website_off_domain`, `website_robots`, `website_not_html`, `website_no_text`) and no model
   call; only `website_unreachable` is tried again.
6. **One website reading in flight per business** (an advisory lock, 409 `website_in_progress`); the same address in
   flight is a 200 duplicate; a failed or stalled one is queued again; a done one makes a new source. A source is
   stalled when it is queued or reading and untouched for 15 minutes. The 50 new sources a day of ADR-026 count
   websites, and so does a source queued again: a failed website queued over and over is read over and over.
7. **Stalled jobs are swept by the worker** (T066). At its start, and every 60 s while serving, a worker takes a
   session advisory lock (`pg_try_advisory_lock`, skipped when held), finds jobs whose worker's heartbeat is older
   than 30 s or gone (`get_stalled_jobs`), and retries each at once (`retry_job`); the lost run counts as an attempt,
   and a job at its `max_attempts` is finished `failed`. Not a Procrastinate periodic task (it has no `business_id`).
   Delivery is at-least-once, so handlers stay idempotent (ADR-016).
8. **What a person cannot see must not reach the model, as far as code can tell without CSS.** The HTML to text
   drops `script`, `style`, `noscript`, `template`, `svg`, `iframe`, `noframes`, the head, comments and every
   attribute, and every element that is `hidden`, `aria-hidden="true"`, a `dialog` without `open`, or whose own
   `style` says `display:none`, `visibility:hidden`, `opacity:0` or `font-size:0` (CSS comments and escapes are
   removed first, so `display:/**/none` is read as what it is). Only text encodings are read (an allow-list of
   WHATWG labels; `base64`, `punycode` and the other Python codecs are passed over). **Not detectable, and so not
   dropped:** text moved off screen (`left:-9999px`, `text-indent`, `clip`), and text hidden by a class whose
   stylesheet is elsewhere. Such text can carry the same orders a visible paragraph can, which is why the defence
   is not this filter alone: the extraction prompt treats the page as data, and code keeps a suggestion only if
   its quote is found verbatim in the page and its fields pass the schema and the policy check. The website eval
   set counts these two cases apart (`prompt` layer: the model must refuse the order) from the ones code removes.
9. **`httpcore` is declared** in `apps/api/pyproject.toml` (the adapter uses it directly; httpx's transport takes
   no backend). The lock gains only that declaration.

## Consequences

Good: a typed address cannot reach our network; a reading never holds a request; a killed worker's jobs run again;
nothing of a site is in a log line or an audit payload.

Bad: the job role can write pages and counts in any business for code that can `SET ROLE` (decision 4), until T043. No
original means a page that changes leaves only our text of it. A worker that is slow, not dead, past 30 s without a
heartbeat can have its job run twice (idempotent by design, costs a repeated model call). A site that needs
JavaScript gives nothing (`website_no_text`, with the offer to upload a file).

## Alternatives considered

- **Parse in the request, as T206 does.** A minute of untrusted I/O inside a request.
- **A loopback port in the guard's allow-list for the demo.** A hole in the guard itself; the demo site is a worker
  adapter answering `.example` hosts only when `APP_ENV=local` (step 4).
- **A Procrastinate periodic task for recovery.** It has no `business_id` and runs in no business's scope.
- **The HTML kept in Storage.** See decision 3.

## Revisit when

The worker has its own login (T043), when decision 4's residual goes; a site needs JavaScript often enough that a
headless browser pays for itself; or a re-read on a schedule (KA-10) is built.
