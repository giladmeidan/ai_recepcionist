# Upload business documents (T206)

What the owner does, what runs, and how to look at it. Written with step 3 (the reading); the screens
are step 4's, below.

## What happens to a file

1. `POST /v1/businesses/{id}/sources/files?name=...` takes the file's bytes (PDF, DOCX, TXT or CSV with a text
   layer; at most 10 MB, 30 PDF pages, 60,000 characters). It reads the type from the bytes, refuses what it cannot
   read with a code and keeps nothing, stores the original in Storage with the caller's own token, stores the text
   of each page, and queues one `sources.extract` job. The same bytes again are the same source.
2. The worker (`make start` runs it; `make worker` runs it alone with a sample job) takes the job. It marks the
   source `reading` (the list shows it at once), cuts the pages into chunks of up to 6,000 characters, and asks
   Haiku (`document-extract-v3`) once per chunk, three chunks at a time (`reading.py`): a dense chunk takes about 30 s,
   and ten of them one by one would pass the attempt's 300 s. A chunk with about 100 services or more is cut off at
   16,000 tokens and the document fails `model_cut_off` (the screen says to split it): see the task file. Each call's cost is a row of `llm_calls`, written even when the
   attempt later fails.
3. Code decides what stays (`modules/sources/verify.py`, numbers in `numbers.py`, which the setup interview shares): a
   fact is kept only when its quote is on its page, every number it states is in the quote (a price with its cents, a
   time with its minutes, a dated day with its day AND month, a phone as one run, and every run of digits in any text
   it states), and a service or a person is named in the quote. The rest is dropped and counted. What stays goes to
   `proposals.suggest` as a suggestion from the file (name, page, the quote, the upload day), at most 200 open in all
   and 5 per key; a value an owner rejected before is not suggested again from a file.
4. The source is `done` with its counts (new, already known, dropped, over the caps, rejected before), and
   `knowledge_source.read` is written with no actor. Nothing reaches the Brain until a person approves.

A failure: two attempts, 300 s each. After the last (or at once for no key, a refusal or a budget) the source is
`failed` with a code: `model_unavailable`, `model_budget`, `model_refused`, `model_failed`, `model_cut_off`,
`timed_out` or `internal_error`. The owner can upload the same file again to queue it again; a source queued or
reading for 15 minutes is listed `stalled` and is queued again the same way.

A PDF's hidden text (invisible render mode, a white fill, under 2 points) is not read, like a DOCX's hidden text.
The day of the upload, which a dated exception is counted from, is the business's day (its time zone travels in the
job's payload).

## Look at it

- The list: `GET /v1/businesses/{id}/sources`.
- A source and its counts, as the owner's role cannot reach them: `select status, failure_code, suggested_count,
  known_count, dropped_count, over_cap_count, rejected_before_count from public.knowledge_sources`.
- What a reading cost: `select prompt_version, outcome, cost_usd from public.llm_calls where purpose =
  'document_extract'`.
- What it did: `select action, payload from public.audit_events where action like 'knowledge_source.%'`. A payload
  holds codes and counts, never a name or a word of the file.

## Money

The worker has one Claude port, like the API, and no budget of its own (T323, ADR-039): before each call it reads what the
platform spent in the spend window (`LLM_SPEND_WINDOW_SECONDS`) from `llm_calls` and refuses past `LLM_PLATFORM_DAILY_CAP_USD`, and
each business may spend `SOURCES_DAILY_CAP_USD` (0.50; documents and websites together) in that window: at the cap the source
fails `model_budget`. The worker does not start without the platform cap, except under `APP_ENV=local`. A
process with no key fails each source with `model_unavailable` and spends nothing. Evals and recordings are Haiku only
and capped: `make record-documents` (0.25) and `make eval EVAL_ARGS="--set documents"` (`EVAL_BUDGET_USD`, at most 1.00).

## The screens

- **"מוח עסקי", the "מקורות" tab** (`/businesses/<id>/details?view=sources`): "העלאת מסמך" (owner and administrator;
  an operator or a viewer sees the list and no upload), then the list, newest first: the name, the type, the pages, a
  status (ממתין לקריאה, בקריאה, נקרא, לא נקרא, נתקע) and, for a read one, what it found (new suggestions, already
  known, not added and why, pages without text) with a link to the waiting suggestions. The list asks again every 2
  seconds while a document is queued or being read. A refusal has its own message, and the focus goes to it.
- **The setup's מקורות step** has the same upload and list.
- **A file's suggestion** in "ממתין לאישור" shows the file's name, "עמ׳ N" and the quoted words; a rule that fits none
  of the twelve policy topics (suggested as a FAQ) says so.
- The browser posts the file to `/<locale>/businesses/<id>/sources/files` (a route handler: a server action takes 1
  MB), which checks the origin, counts at most 10 MB, and gives the API the same bytes with the owner's token.
  Nothing of the file is logged.

## Not built yet (later tasks)

Opening or deleting an original (KA-9); photos and scans (KA-10). Websites are [read-website](read-website.md).
