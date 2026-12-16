# Read the business's website (T207)

What the owner does, what runs, and how to try it on a laptop with no internet. ADR-027 has the reasons.

## What the owner does

1. Opens the setup's מקורות step (`/businesses/<id>/setup`) or "מוח עסקי", the "מקורות" tab, and types the address of
   the salon's website in "קריאת אתר" (owner and administrator; an operator or a viewer sees the list and no
   form). The field is filled with the Brain's `location.website` when that is an address we can read. No `https://`
   is needed.
2. Presses "קריאת האתר". The address is checked at once. A refusal is a red line under the field, the focus goes to
   it and nothing is stored (see the codes below). Otherwise the website is a row in the list: "ממתין לקריאה",
   then "בקריאה", then "נקרא" with the host, the pages read, "נקרא היום" and what it found.
3. In the setup chat the agent says what happened, in a bubble at the time the source finished: "קראתי N עמודים
   באתר ...", what it found (for example "מצאתי 2 שירותים. הם ממתינים לאישור שלכם במוח העסקי.") and a link
   "לבדיקת ההצעות". A failed reading has a bubble too, with the reason and what to do. The words are made by code
   from the row, never by the model, so they are the same after a reload.
4. In "מוח עסקי", "ממתין לאישור", each suggestion from a website shows the host and the path of its page as plain
   text (never a link) and the quoted words. Nothing reaches the Brain until a person approves.

## What runs

`POST /v1/businesses/{id}/sources/website` `{address}` checks the address (`sources/website.py`), stores the source
and queues one `sources.read_website` job. The worker (`make start` runs it) reads the site through the guarded
fetcher (public addresses only, at most 20 pages of the same site, `robots.txt` honoured), stores the page texts,
and asks Haiku (`document-extract-v3`) as for a document. Code keeps a fact only when its quote is on its page.
Details, limits and codes: the task file `tasks/T207-website-reading.md`, `docs/runbooks/upload-documents.md`
(the shared reading), `docs/runbooks/job-queue.md` (the sweep of stalled jobs).

## What the screen says when it cannot

| Code | The owner reads (in short) |
|---|---|
| `address_invalid` | the address does not look like a public website; no IP, no port, no "localhost" |
| `website_in_progress` | another website is being read; wait for it |
| `website_unreachable` | the site did not answer; check the address and try again |
| `blocked_address` | the address is not a public one and is not read |
| `website_off_domain` | the address leads to another site; give the address of the business's own |
| `website_robots` | the site asks not to be read by programs |
| `website_not_html` | the address is not a web page |
| `website_no_text` | the page has no text we can read (it may need JavaScript); upload a file instead |
| `model_unavailable` | websites cannot be read now (the model is not available); enter the address again later |
| `model_budget` | the reading stopped at the usage limit; enter the address again later |
| `model_refused`, `model_failed` | the reading did not work; upload the price list or another document as a file (refused), or enter the address again (failed) |
| `model_cut_off` | the site is too long to read at once (the answer stayed cut off after halving, or the reading used its model calls; not tried again); upload the important pages as files |
| `timed_out` | the reading took too long; enter the address again |
| `internal_error` (and any code not listed) | there was a fault; enter the address again |

A website has its own words for every code, the model's too (`Website.failure.*`, `WEBSITE_FAILURES` in
`apps/web/src/sources/view.ts`); a file's words say "upload the file again", which a website never needs.
A failed or stalled website is read again with the row's "קריאה חוזרת" button (owner and administrator), or by
giving the same address again: either way it is a new reading, not a continuation.

## Try it on a laptop with no internet (the demo salon's site)

`https://dana-salon.example` is an invented site: four pages of the demo salon "מספרת דנה", in
`packages/eval-datasets/websites/dana-salon.example/`. `js-only.example` is a page with no text, for the failure.
No real name ends with `.example` (RFC 2606).

1. `make up`, then `make start`. `make start` runs the worker with `APP_ENV=local WEBSITE_DEMO_SITES=1`.
2. Sign in (`make demo-salon` prints an account), open the setup's מקורות step, type `dana-salon.example`, press
   "קריאת האתר". It needs a key in `.env` for the model (Haiku); with none, the row fails with `model_unavailable`
   and the chat says so.
3. Every other address, a real one included, goes to the guarded fetcher as it would in production.

How it is held: `aibos_workers/demo_sites.py` is a fetch port that decides for each request (`robots.txt` and every
redirect hop included). It answers only a host that is `example` or ends in `.example`, from a table of files made
when the worker starts (never a path joined from the URL); everything else is handed unchanged to the guarded
adapter. It is on only with `WEBSITE_DEMO_SITES=1` **and** an explicit `APP_ENV=local`: with the setting on and
anything else the worker does not start (exit 1, a line that says why). The API never reads the setting. In a
hosted deployment leave it unset.

## Look at it

- The list: `GET /v1/businesses/{id}/sources` (`address`, `pages_not_read`, `suggested_kinds`, `finished_at`).
- A source: `select kind, name, address, status, failure_code, suggested_count, pages_not_read from
  public.knowledge_sources where kind = 'website'` (as an administrator; the owner's role cannot reach all of it).
- What it cost: `select outcome, cost_usd from public.llm_calls where purpose = 'document_extract'`.
- What it did: `select action, payload from public.audit_events where action like 'knowledge_source.%'`; a payload
  holds codes and counts, never the address or a word of the page.

## Money

As for documents: one Claude port per worker process, bounded by the platform cap and the business's `SOURCES_DAILY_CAP_USD`,
both read from `llm_calls` (T323, ADR-038); the cap is shared with documents. The website evals are
`make eval EVAL_ARGS="--set websites"` (Haiku, `EVAL_BUDGET_USD` at most 1.00, no network: invented sites and a
fake fetcher).

## Not built yet

A scheduled re-read, closing a suggestion whose fact left the page, a site that needs JavaScript, sitemaps, PDFs
linked from a site, deleting a reading (KA-9, KA-10, later tasks).
