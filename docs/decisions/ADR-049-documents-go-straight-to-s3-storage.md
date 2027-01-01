# ADR-049: Documents go straight to S3-compatible storage by a signed address

## Status

Accepted, 1 January 2027 (the owner's yes of that day to step 1 of T378, and to the job role's page numbers). Replaces
ADR-026 decision 5 and part of decision 6, and ADR-002's "the first adapter is Supabase Storage".

## Context

The owner wants the upload built as a base for production: no file in our servers' memory, and no vendor chosen. Until
now the API held the whole file, parsed it in a thread it could not kill, and stored the original in Supabase Storage.
Almost every file store speaks the S3 protocol; its servers differ in what they enforce.

## Decision

1. **One port, one adapter, any vendor.** `StoragePort` signs an upload, and reports the size of, reads and deletes a
   file. The one adapter signs with `botocore` (Apache 2.0, imported in one file) and sends its own requests with
   `httpx` on the event loop, so that a server that stalls holds nothing. Address, region, bucket and two key pairs
   are settings. No code names a vendor or uses one vendor's own feature.
2. **The browser uploads.** The API checks role, daily cap, name, type and size, writes the source as `uploading`, and
   signs one `PUT` for a path it makes itself, with one type and size, for 10 minutes. The browser then says
   "finished", which queues the job. Both write an audit event. The address is a secret: answered once, never logged.
3. **The worker trusts nothing that was uploaded.** It measures while it reads, takes the type from the bytes, and
   parses in a process of its own with limits, before any model sees a word. A refused file is deleted.
4. **Two keys.** The API loads the signing pair only and the worker the reading pair only. Where the server can, the
   first only writes and the second only reads and deletes. The job role gains UPDATE of `file_type`, `size_bytes` and
   `sha256` on `knowledge_sources` and INSERT of `documents.page_number`; the insert policy on `storage.objects` is dropped.
5. **Locally**, `make up` runs Versity S3 Gateway beside Supabase, whose own S3 door stays closed (T020). The storage
   contract also runs on Garage, a second server, to keep the base common.

## What the common base cannot promise

| Limit | At upload | In our code, for every vendor |
|---|---|---|
| Size | Signed, **not certain**: Garage stored more than the signed size when the request was framed unusually, Versity refused it | The worker measures first and while it reads, and stops at 10 MB: the only sure limit. A provider should also have a size limit of its own on the server |
| Type | Signed; both servers tried refused another | The worker decides the type by the bytes |
| One write only | Asked for (`If-None-Match: *`); Garage ignores it. After a delete the address works again until it ends | One path, 10 minutes, and a source is read once. What is written later is read by nobody (step 2 cleans it) |
| Who may read; deletion by age | Private bucket; differs by vendor | No address for reading is ever made; our own cleanup (step 2) |

## Consequences

Good: the API holds no file; a damaged file harms only its own reading; another vendor is a change of settings.

Bad:

- **The database's second check on the stored file is gone.** The policy on `storage.objects` re-checked the person's
  role when the file arrived. An S3 server knows our keys, not our users, and that check was one vendor's feature. Now
  only the API's role check guards a file, the path comes from the server alone, and an address already signed works for
  its 10 minutes even if the person loses the role.
- Files stay behind until step 2: unfinished uploads, files kept after a failed model call, later writes. Originals
  already in Supabase's bucket stay and nothing reads them.
- The reading process is still the worker's system user, with its files and network. macOS enforces no memory limit.
- A reading takes one of the background lane's two places (T379, ADR-047), so other background work can wait behind
  documents. A customer's WhatsApp answer does not: it runs in the other lane.
- One more container locally, curl 7.86 or newer for its setup, and one more dependency.

## Alternatives considered

- **Keep relaying through the API.** The owner refused: the file sits in the server's memory.
- **Supabase Storage's own signed uploads, or its S3 door.** One vendor's feature; the door's keys are public constants.
- **Write the signing by hand.** Security code of our own, for every vendor.

## Choosing a provider later

Only the general base is built (owner); none is recommended or tried. Before one is used:

- [ ] Run `test_storage_contract.py` against it (`docs/references/object-storage.md`).
- [ ] Give its bucket a size limit of its own on the server, if it has one; check what it does with a body longer or
  shorter than signed, however it is framed.
- [ ] A private bucket, no address for reading, and the cross-origin rule for the app's real origin only.
- [ ] Whether the API's key can be made write-only. Where it cannot, that key could also read every document.
- [ ] Whether it refuses a second write, and what it answers for a missing file: some answer 403, which we show as
  `storage_unavailable`.
- [ ] Encryption at rest, region, backups, deletion by age, price.

## Revisit when

Hosting is chosen (its vendor, account, keys, cost and a malware scan), or an original must be opened or served.
