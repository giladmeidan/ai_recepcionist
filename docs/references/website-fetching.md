# Fetching an owner's website safely (T207)

Last verified: 2026-12-07 (task T207 step 1: Python 3.12.14, httpcore 1.0.9, httpx 0.29.0, anyio 4.16.0, lxml 6.2.1; every
fact below was read in the installed source or run on this machine, none from memory)

## Use this when
Changing `apps/api/src/aibos_api/core/fetch.py`, `modules/sources/{website,crawl,html_text}.py`, or when asking whether
something that fetches an owner-given address could reach a private network.

## Facts that decide the design
- **httpcore's pool takes a network backend, httpx's transport does not.** `httpcore.AsyncConnectionPool(network_backend=...)`
  calls `backend.connect_tcp(host, port, timeout, local_address, socket_options)` once per new connection
  (`httpcore/_async/connection.py`, `_connect`), then, for `https`, `stream.start_tls(ssl_context, server_hostname=...)` where the
  name is `request.extensions["sni_hostname"]` or else the URL's host. So a backend that connects to a checked IP while the URL
  keeps the host leaves the certificate checked against the host. `httpx.AsyncHTTPTransport` builds its own pool and exposes no
  backend, so the adapter builds the httpcore pool itself. `httpcore` is locked as httpx's dependency and is also declared in `apps/api/pyproject.toml` (the adapter imports it
  directly; the lock gained only that declaration, ADR-027 decision 9).
- A pool built this way reads no environment (`HTTP_PROXY`, `HTTPS_PROXY`, `ALL_PROXY`: proxies are httpx's `trust_env`), keeps no
  cookies and follows no redirects. `tests/websites/test_fetch.py` sets the proxy variables and proves a direct connection.
- `include_request_headers` adds `Host` (with a port if the URL has one); the adapter sets `Accept-Encoding: identity`,
  `Connection: close`, a fixed `User-Agent`.
- anyio's `connect_tcp` given an IP literal connects without a lookup; `httpcore.AnyIOBackend` is public.
- An exception that is not an `httpcore` error (ours: `FetchError`) raised inside `connect_tcp` passes through the pool unchanged
  (`_connect` retries only `ConnectError` and `ConnectTimeout`, and `retries=0`).

## What a reading may ask (ADR-027 decision 2)
- 20 pages fetched (errors and pages with no text count), 60 requests in all (`robots.txt` and each redirect hop count),
  60 s, 60,000 characters, 5 redirects a page, a page address of at most 2,000 characters once quoted.
- `robots.txt` is read through the same port and may redirect inside the site (`www.` twin, `http` to `https`). Its rules
  are matched by `crawl._matches`, which finds the parts between `*` one after the other and never goes back: a regular
  expression built from a site's rule backtracked for seconds on `/*a*a*a*a$` against a 400-character path, on the
  event loop every business's jobs share. Rule and path are percent-encoded the same way before they are compared.

## `ipaddress` on Python 3.12.14 (run here)
- `224.0.0.1` and `ff02::1`: `is_global` is True, `is_multicast` is True. Multicast must be named.
- `64:ff9b::7f00:1` (NAT64 of 127.0.0.1): `is_global` True and `is_reserved` True.
- `::7f00:1`: `is_global` True, `is_reserved` True. `fec0::1` (site-local): `is_global` True, `is_site_local` True: refused by name.
- `::ffff:127.0.0.1`: `is_global` False, `.ipv4_mapped` is 127.0.0.1. `::ffff:8.8.8.8`: `is_global` True.
- `2002:7f00:1::`: `.sixtofour` is 127.0.0.1. `2002:0808:0808::1`: `is_global` False but `.sixtofour` is a public IPv4.
- `0.0.0.0`, `100.64.0.1`, `169.254.169.254`, `198.18.0.1`: `is_global` False. `240.0.0.1`, `255.255.255.255`: `is_reserved` True.
The rule (`core/fetch.py::is_public_address`): an IPv6 address carrying an IPv4 one (`::ffff:0:0/96`, `64:ff9b::/96`, `2002::/16`) is
judged by the IPv4 inside; otherwise `is_global` and not multicast, reserved or site-local.

## Not verified
- The system resolver's reading of exotic IPv4 spellings differs by OS (`127.1`, `0x7f.1`, `2130706433`); the adapter refuses a
  host whose last label starts with a digit before any lookup, so it does not depend on it.
- Behaviour against real TLS servers: no test connects to one (no network in tests); the first real read is the owner's.
