# S3-compatible file storage (T378, ADR-049)

Last verified: 2027-01-01. "Tried" means run on a Linux cloud machine that day; a real browser against a vendor, a Mac
and any hosted vendor were not tried. Vendor pages were read through a summarizing fetch tool.

## Use this when

Changing `core/storage.py`, `core/storage_s3.py`, `core/storage_settings.py`, `scripts/storage.sh` or
`scripts/storage-images.txt`, or choosing a provider.

## Signing with botocore, sending with httpx

- botocore 1.45.11 (Apache 2.0). `generate_presigned_url` is arithmetic only, no request.
- With `signature_version="s3v4"`, path-style addressing and `ContentType`, `ContentLength` and `IfNoneMatch` in the
  parameters, the signed headers are `content-length;content-type;host;if-none-match` (tried). The browser sends the
  type and `If-None-Match` itself and sets the length from the file.
- `request_checksum_calculation` and `response_checksum_validation` are `when_required`: the newer defaults add a
  checksum that not every S3 server takes.
- The library reads the machine's own vendor files and environment unless stopped; the adapter stops it.
- The library only signs. `HEAD`, `GET` and `DELETE` carry `S3SigV4Auth` headers and are sent by `httpx` on the event
  loop (tried on both servers): a limit or a cancel ends a request at once. The library's own blocking read in a thread
  could not be given up: closing its body waited for the read, on the event loop (measured).
- The body is read raw (`aiter_raw`): a file stored with a `Content-Encoding` is not decompressed.
- Its DEBUG records hold signed addresses and key ids: `core/logs.py` drops `botocore` and `urllib3` below WARNING.
- A `HEAD` answer has no body, so a missing bucket looks like a missing file; the following read tells them apart.
- Docs: [botocore client reference](https://botocore.amazonaws.com/v1/documentation/api/latest/reference/services/s3/client/generate_presigned_url.html)
  (not re-read for this file).

## The two local servers

Images by digest in `scripts/storage-images.txt`, both with arm64 builds.

| | Versity S3 Gateway v1.12.0 (`make up`, tests) | Garage v2.1.0 (tests only) |
|---|---|---|
| Who may do what | Users and a bucket policy: one key only writes, one only reads and deletes (tried) | No bucket policy; a key may read or write, and write includes delete ([compatibility](https://garagehq.deuxfleurs.fr/documentation/reference-manual/s3-compatibility/)) |
| A second write with `If-None-Match: *` | 412 (tried) | Accepted: the header is ignored (tried) |
| A body longer than signed | Refused, also when framed unusually (tried) | Refused when sent normally; **stored** when framed unusually (tried) |
| Another type, path or a late address | Refused (tried) | Refused (tried) |

- Versity: Apache 2.0, [repository](https://github.com/versity/versitygw). It would not make a bucket in an invented
  region (tried), so the local region is `us-east-1`. Users are made with `PATCH /create-user` under the root key.
  `--quiet` keeps signed addresses out of its request log.
- The local cross-origin rule allows `PUT` from `http://127.0.0.1:*` and `http://localhost:*` with `content-type` and
  `if-none-match`.

## curl

`scripts/storage.sh` makes the bucket, users, policy and rule with `curl --aws-sigv4`, the key on standard input.
Tried with the `curlimages/curl` images: 7.75 to 7.85 are refused (403); 7.86, 8.1.2 and 8.7.1 work. From Apple's
sources: macOS 13.0 ships 7.84, macOS 14 and later 8.1.2 or newer.

## Docker images

`docker save` then `docker load` does not keep an image's digest on every Docker, so CI saves and restores the two
images under a local tag made from the digest (`storage_image_tag`), and everything that looks for an image accepts it.

## Notes for choosing a provider (documentation only, nothing tried)

Neither is recommended. The checklist is in ADR-049.

- Both Amazon S3 and Cloudflare R2: a signed `PUT` with a signed type, `If-None-Match: *` (412 when the file is there),
  an address that works until it ends, a cross-origin rule set on the bucket. Neither page read promises that a signed
  size is enforced.
- [R2 presigned URLs](https://developers.cloudflare.com/r2/api/s3/presigned-urls/): no form `POST`, no custom domain.
- [R2 S3 API](https://developers.cloudflare.com/r2/api/s3/api/): region `auto` (`us-east-1` means the same), no bucket
  policies.
- [R2 tokens](https://developers.cloudflare.com/r2/api/tokens/): no permission that only writes.
- One outside test of R2 saw other lengths refused and one case cut to the signed size (not checked here).
- [S3 conditional writes](https://docs.aws.amazon.com/AmazonS3/latest/userguide/conditional-writes.html): the page does
  not mention signed addresses.

## Another server

`tests/integration/test_storage_contract.py` runs on the fake, Versity and Garage. To point it at another server set
`CONTRACT_STORAGE_ENDPOINT_URL`, `..._REGION`, `..._BUCKET`, `..._UPLOAD_KEY_ID`, `..._UPLOAD_KEY_SECRET`,
`..._READ_KEY_ID` and `..._READ_KEY_SECRET`, then run it with `-k external`. It writes and deletes under `contract/`.
It does not try an oversized body framed unusually, and it does not ask every server to refuse a second write.
