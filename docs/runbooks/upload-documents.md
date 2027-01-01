# Upload business documents (T206, T378)

What the owner does, what runs, and how to look at it. The file goes from the browser straight to file storage
(ADR-049); locally that is the file server of `make up` ([local-stack](local-stack.md)).

## What happens to a file

1. **Start.** `POST /v1/businesses/{id}/sources/uploads` with the name and size (PDF, DOCX, TXT or CSV; at most 10 MB).
   The API checks the role, the type, the size and the daily cap, writes the source `uploading` with its audit event
   and answers a signed address for one `PUT`, valid 10 minutes. The browser sends the file there with progress, then
   calls `POST .../sources/uploads/{source_id}/finished`: `queued`, an audit event and one `sources.extract` job.
   Sent again, "finished" changes nothing.
2. **Take in.** The worker marks the source `reading`, measures the file while it copies it (10 MB at most), claims its
   hash, and reads it in a process of its own (20 s and, on Linux, 512 MB): at most 30 PDF pages and 60,000
   characters, the type taken from the bytes. It stores the text of each page. A refused file is deleted from storage.
3. It cuts the pages into chunks of up to 6,000 characters and asks Haiku (`document-extract-v3`) once per chunk, three chunks at a time (`reading.py`): a dense chunk takes about 30 s,
   and ten of them one by one would pass the attempt's 300 s. A chunk with about 100 services or more is cut off at
   16,000 tokens and the document fails `model_cut_off` (the screen says to split it): see the task file. Each call's cost is a row of `llm_calls`, written even when the
   attempt later fails.
4. Code decides what stays (`modules/sources/verify.py`, numbers in `numbers.py`, which the setup interview shares): a
   fact is kept only when its quote is on its page, every number it states is in the quote (a price with its cents, a
   time with its minutes, a dated day with its day AND month, a phone as one run, and every run of digits in any text
   it states), and a service or a person is named in the quote. The rest is dropped and counted. What stays goes to
   `proposals.suggest` as a suggestion from the file (name, page, the quote, the upload day), at most 200 open in all
   and 5 per key; a value an owner rejected before is not suggested again from a file.
5. The source is `done` with its counts (new, already known, dropped, over the caps, rejected before), and
   `knowledge_source.read` is written with no actor. Nothing reaches the Brain until a person approves.

The same bytes again are one live source of the business: the new row ends `failed`, `duplicate`. A failed or stalled
document is read again by uploading it again, as a **new** row (only a website is queued again). Every started upload
counts in the 50 a day, whatever became of it.

## When it fails

Two attempts, 300 s each for the model. The source is then `failed` with a code, or at once where trying again is
useless:

| Code | Meaning | The file in storage |
|---|---|---|
| `file_empty`, `file_too_large`, `file_too_long`, `file_is_image`, `file_no_text`, `file_encrypted`, `file_type_unsupported`, `file_unreadable` | Refused by the worker | Deleted at once |
| `duplicate` | Another live source holds the same bytes | Deleted at once |
| `upload_missing` | "Finished", and no file is there | Nothing to delete |
| `storage_unavailable` | Storage did not answer, or the worker has no storage settings (two attempts) | Stays |
| `model_unavailable`, `model_budget`, `model_refused`, `model_failed`, `model_cut_off`, `timed_out` | The model, or no key or budget | Stays |
| `internal_error` | A fault of ours, also a reading process that did not start | Stays |

In the list only: `upload_unfinished` (`uploading` for 15 minutes; "finished" is still accepted) and `stalled` (queued
or reading, untouched for 15 minutes). Neither blocks another upload. Nothing cleans up the files left behind yet.

A reading runs in the worker's `background` lane (ADR-047, [job-queue](job-queue.md)), so a customer's WhatsApp answer
does not wait behind a document. One process started with `--lane all` gives no such promise.

A PDF's hidden text (invisible render mode, a white fill, under 2 points) is not read, like a DOCX's hidden text.
The day of the upload, which a dated exception is counted from, is the business's day (its time zone travels in the
job's payload).

## Look at it

- The list: `GET /v1/businesses/{id}/sources`.
- The upload: 503 `unavailable` at the start means the API has no storage settings (`make up`, then restart). A browser
  upload that fails with the `files` line of `make status` red is the file server. The worker logs one line per reading
  process: reason, exit status, seconds. Nothing gives an address to open an original.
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
  an operator or a viewer sees the list and no upload), with the upload's progress and a way to try again, then the list, newest first: the name, the type, the pages, a
  status (בהעלאה, ממתין לקריאה, בקריאה, נקרא, לא נקרא, נתקע) and, for a read one, what it found (new suggestions, already
  known, not added and why, pages without text) with a link to the waiting suggestions. The list asks again every 2
  seconds while a document is being uploaded, queued or read. A refusal has its own message, and the focus goes to it.
  When the reading refuses the file, the upload card keeps the reason and the next step until the screen is left.
- **Signed out during an upload:** the file is kept; the card has a link to sign in (new tab) and "try again", which
  sends only what is missing.
- **The setup's מקורות step** has the same upload and list; its later steps show an upload that is still going, stopped
  or was refused.
- **A file's suggestion** in "ממתין לאישור" shows the file's name, "עמ׳ N" and the quoted words; a rule that fits none
  of the twelve policy topics (suggested as a FAQ) says so.
- The browser calls two route handlers, `/<locale>/businesses/<id>/sources/uploads` and `.../<sourceId>/finished`
  (they hold the user's token; they check the origin), and puts the file itself to the signed address. No server of
  ours receives the file.

## Not built yet (later tasks)

Opening or deleting an original (KA-9); cleaning unfinished uploads and files nothing names; photos and scans (KA-10). Websites are [read-website](read-website.md).
