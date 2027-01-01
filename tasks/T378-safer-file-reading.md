---
id: T378
title: Documents go straight to file storage, and a damaged one blocks nobody
group: phase-3
track: full
tags: schema security ui
depends: T206
touches: `apps/api/src/aibos_api/modules/sources`, `core/storage.py`, `apps/workers`, `apps/web/src/sources`, a migration on `knowledge_sources`, ADR-026 and the upload runbook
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

## Proposed scope, second version (orchestrator; the planner writes the full brief after the owner's yes)

The first version kept the upload in the API and read it there in a process of its own. The owner refused it on 2027-01-01: "Need to build it as a prod base / File uploads can’t be
uploaded on server memory / Something like s3 etc". The first version went with that answer (T378-1).

### Goal
A document goes from the browser straight to private file storage. Neither the web app's server nor the API ever holds it. The worker reads it from there in a limited process, so a damaged file harms only itself.

### In scope
1. The API checks the role, the daily limit, the name, the type and the size, writes the source as `uploading`, and gives the browser a one-time address for exactly one file. It never receives the bytes.
2. The browser uploads with progress. Storage itself refuses a file over 10 MB, a type not on the list, and a second write.
3. The worker copies the file in small pieces to a temporary file on disk, hashes it, and reads it in a separate process (20 s, 512 MB on Linux, empty environment, checked answer), at most two at a time
   and never in the way of customers' messages. Only then does the model see text, as today.
4. The screen: uploading with a percentage, being read, ready with its counts, or failed with the reason. A refused file is deleted from storage at once.
5. `StoragePort` gains "address for an upload", "read in pieces" and "delete", with a fake, so that S3 is another adapter and not a rebuild.
6. Migration on `knowledge_sources` only: the `uploading` status, type, size and hash filled in later, and the worker's right to write them. No other table.

### Later steps (each its own yes)
- Step 2: the owner deletes a document; a cleanup of unfinished uploads after 24 hours and of files whose business or document is gone. No route deletes a business today.
- Step 3, with hosting: the AWS S3 adapter and bucket in Tel Aviv, a key each for the API (write) and the worker (read and delete), a malware scan. Needs an account, secrets and money.

### Acceptance criteria
1. The browser's upload goes to storage; the upload routes of the web app and the API no longer take a file's bytes.
2. Another business's member, a viewer and a stranger get no address; an address works for one path, once, for a limited time; nobody can read a file back with one.
3. Over 10 MB or a wrong type is refused on the screen before the upload and by storage if the screen is passed by.
4. Every document read today gives the same text and suggestions.
5. A reading that never ends or needs too much memory ends `failed` with its reason; its file is deleted, the next document is read, and a customer's message is answered meanwhile.
6. Closing the browser, a repeated "finished" and a worker restart leave no stuck document and no second reading.
7. Every started upload counts in the 50 a day, a refused one too.
8. The worker's storage key is in no browser, API response, log or reading process.
9. Hebrew and English states at phone and desktop width.

### Checked on the local stack (2027-01-01)
Supabase Storage v1.98.8 gave an owner an upload address and refused a stranger one; refused 10 MB + 5 bytes (413), a wrong type (415) and a second write (409); let the browser's origin through; an address
lives 2 hours; a reading without the key was refused, with the worker's key it worked. No new account or secret was used.
