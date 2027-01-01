---
id: T378
title: Documents go straight to file storage, and a damaged one blocks nobody
group: phase-3
track: full
tags: schema security ui
depends: T206
touches: `apps/api/src/aibos_api/modules/sources`, `core/storage.py`, `core/settings.py`, `apps/workers`, `apps/web/src/sources`, a migration on `knowledge_sources`, `scripts/stack.sh`, `.github/workflows/ci.yml`, a new ADR
status: planned
lane: project thread
branch: task/T378-safer-file-reading
pr:
done:
waits:
spend:
---
# T378: Documents go straight to file storage, and a damaged one blocks nobody

The repository is public: say what the feature does, never how to build a file that abuses the weakness, in the code, the tests, the pull request and this file.

## Proposed scope, third version (orchestrator; the planner writes the full brief after the owner's yes)

The owner on 2027-01-01: "Need to build it as a prod base / File uploads can’t be uploaded on server memory / Something like s3 etc", then "It’s not necessarily will be aws / I didn’t plan a
deployment vendor / So build the base not for a specific vendor". Versions one (read beside the API) and two (Supabase's own API now, AWS later) are replaced by this.

### Goal
A document goes from the browser straight to private file storage of any vendor that speaks the S3 protocol. No server of ours receives the upload. The worker reads it from there in a limited
process, so a damaged file harms only itself. Choosing or changing the vendor is a change of settings.

### In scope
1. The API checks the role, the daily limit, the name, the type and the size, writes the source as `uploading`, and signs an address for one path, type and exact size, valid 10 minutes.
2. The browser uploads with progress. A signed S3 `PUT`, not a form `POST`: Cloudflare R2, for one, has no form `POST`.
3. The worker checks the stored size, copies the file in small pieces to a temporary file on disk, hashes it, and reads it in a separate process (20 s, 512 MB on Linux, empty environment, checked
   answer). Only then does the model see text, as today.
4. The screen: uploading with a percentage, being read, ready with its counts, or failed with the reason. A refused file is deleted from storage at once.
5. **One storage part behind `StoragePort`** (sign an upload, size, read in pieces, delete), with a fake and one S3 adapter. Address, region, bucket and keys come from settings; two key pairs, so that a
   vendor that can limit keys gives the API only writing and the worker only reading and deleting. No vendor's name or own feature in the code.
6. **Locally a small free S3 server of our own in `make up`** (Versity S3 Gateway, Apache 2.0), with keys made per machine. Not Supabase's S3 door: its local keys are public constants with full
   rights, and T020 closed it for that. Supabase keeps the database and sign-in, and stays possible as a storage vendor.
7. Migration on `knowledge_sources` only: the `uploading` status, type, size and hash filled in later, the worker's right to write them. It also closes the old upload policy of Supabase's `documents` bucket.
   Originals already there stay where they are; nothing reads them.
8. An ADR: the signed address replaces "Storage with the caller's own token" (ADR-026 decision 5). The API's role check then decides alone; the database's second check on the file itself goes.

### What the common base cannot promise, and what we do
| Limit | At upload | In our code, for every vendor |
|---|---|---|
| Size | The exact size is signed; both servers tried refused another | The worker checks the size first and stops copying at 10 MB |
| Type | The declared type is signed | The worker decides by the bytes |
| One write only | Asked for; Garage ignored it | The address ends after 10 minutes, points at one path of one business, and a source is read once |
| Who may read | Private bucket | No address for reading is ever made |
| Deletion after a time | Differs by vendor | Our own cleanup (step 2), no vendor rule |

### The split with T379 (the worker's two lanes, planned in another thread)
T378 owns one reading, from storage to its result. T379 owns how many jobs run at once and that customers' messages have a lane of their own; T378 builds no pool or lane. Today the worker does one job at
a time (`WORKER_CONCURRENCY`), so until T379 lands a customer's message can wait behind a document, as it can now. "A customer's message is answered meanwhile" in criterion 6 is tested by whichever lands second.

### Later steps (each its own yes)
- Step 2: the owner deletes a document; a cleanup of unfinished uploads after 24 hours and of files whose business or document is gone. No route deletes a business today.
- Step 3, with hosting: choose the vendor, its account, keys and cost; a malware scan.

### Acceptance criteria
1. The browser's upload goes to storage; the upload routes of the web app and the API no longer take a file's bytes.
2. Another business's member, a viewer and a stranger get no address; an address works for one path, type and size, for 10 minutes; nobody can read a file back with one.
3. Over 10 MB or a wrong type is refused on the screen before the upload, and by storage or the worker if the screen is passed by.
4. **The same storage tests pass against two different S3 servers run locally (Versity and Garage), with only settings changed.** A check fails if a vendor's name or own API appears in the code.
5. Every document read today gives the same text and suggestions.
6. A reading that never ends or needs too much memory ends `failed` with its reason; its file is deleted, the next document is read, and a customer's message is answered meanwhile.
7. Closing the browser, a repeated "finished", a second write and a worker restart leave no stuck document and no second reading.
8. Every started upload counts in the 50 a day, a refused one too.
9. The storage keys are in no browser, API response, log or reading process.
10. Hebrew and English states at phone and desktop width.

### Tried on 2027-01-01 (this cloud machine, one script, only the settings differed)
Versity S3 Gateway and Garage 2.1.0 both took the signed upload, refused a longer body, another type and another path (403), refused reading with no key and with the upload address, answered the browser's
cross-origin question, and read and deleted with the key. A second write: Versity refused it (412), Garage took it. No hosted vendor was tried.

### Landing
It changes `scripts/stack.sh` and CI, so it is Guarded: another thread reads and merges it. T373 also changes `core/settings.py`: whoever lands later brings main in. New free library for signing (`botocore`, Apache 2.0).
