# Verified reference library

Last verified: 2026-11-27. Each file lists verified facts (with source links), a recommended approach, gotchas, cost, and a "Not verified" section. Treat "Not verified" items as open questions, not facts. Research pages were read through a summarizing fetch tool, so spot-check load-bearing details (versions, scopes, prices) before depending on them.

| File | What it answers | Last verified |
|---|---|---|
| [supabase-local.md](supabase-local.md) | Supabase CLI local stack, migrations, seeding, local Auth/JWT signing, Storage, test resets, GitHub Actions CI | 2026-11-27 |
| [rls-from-fastapi.md](rls-from-fastapi.md) | Postgres RLS from a direct-connection Python backend: claims, SET LOCAL ROLE, pooling, DB role, JWT verification, policy shapes, isolation tests | 2026-11-27 |
| [python-api-stack.md](python-api-stack.md) | FastAPI / Pydantic v2 / SQLAlchemy async / psycopg 3 / uv versions, layout, SSE, OpenAPI to TypeScript, ruff + mypy, time-zone names (tzdata) | 2026-11-28 |
| [job-queue.md](job-queue.md) | Postgres-backed job queues (Procrastinate vs PGQueuer vs others), pooler caveats, testing | 2026-11-27 |
| [claude-api.md](claude-api.md) | Model IDs, structured outputs, tool use, prompt caching, streaming, token counting, SDK, rate limits, Hebrew notes | 2026-11-27 |
| [llm-testing-and-evals.md](llm-testing-and-evals.md) | Record/replay of LLM calls in pytest, eval harness options, cost cap, model comparison | 2026-11-27 |
| [web-i18n-rtl.md](web-i18n-rtl.md) | Next.js + next-intl, Hebrew RTL, Tailwind logical props, shadcn RTL, fonts, Playwright, Supabase SSR auth | 2026-11-27 |
| [google-calendar.md](google-calendar.md) | Calendar OAuth scopes, verification and testing mode, freebusy/insert, idempotency, time zones, quotas, push | 2026-11-27 |
| [whatsapp-cloud-api.md](whatsapp-cloud-api.md) | WhatsApp Cloud API: pricing and free tier, 24-hour window, webhooks (signature, retries, duplicates, user IDs), sending limits, AI policy, coexistence, Tech Provider, tunnels (M2) | 2026-12-01 |
| [voice-livekit-hebrew.md](voice-livekit-hebrew.md) | LiveKit Agents, SIP, Cloud free tier, Hebrew STT/TTS providers, no-phone testing (M4 since v1.2; written as M3) | 2026-11-27 |
| [israel-telephony-and-privacy.md](israel-telephony-and-privacy.md) | Israeli DIDs and SIP, call forwarding, privacy law pointers (not legal advice) (Voice and Pilot) | 2026-11-27 |
| [github-actions.md](github-actions.md) | CI on GitHub Actions: pinned action SHAs and re-pinning, public repo (free standard runners; no payment method on the account), fork pull request safety, runner specs, branch protection availability, `pull_request` merge ref, `workflow_dispatch`, measured run time, uv `required-version` pin | 2026-11-29 |
| [import-linter.md](import-linter.md) | The API import-boundary check (`make imports`): import-linter 2.17 provenance, `forbidden` and `private_modules` contracts, exit codes, output format, `PYTHONPATH` and cache gotchas, two root packages, limitations | 2026-11-29 |
| [playwright.md](playwright.md) | Playwright for `make e2e`: pinned version, `webServer` array and readiness, `reuseExistingServer`, `gracefulShutdown`, CI install (`install-deps`, no browser cache), browser cache paths, global setup and teardown, what was observed in this repo | 2026-12-02 |
| [connector-logos.md](connector-logos.md) | The Google Calendar and WhatsApp logos on "חיבורים": official sources, file hashes, the brands' rules (no change, not most prominent, size) | 2026-12-17 |
| [document-parsing.md](document-parsing.md) | Reading uploaded PDF, DOCX, TXT and CSV for T206: pypdf vs pdfminer.six on Hebrew reading order (comparison, open decision), DOCX, encodings, limits | 2026-12-06 |
| [object-storage.md](object-storage.md) | S3-compatible file storage for T378: signing with botocore, Versity and Garage, curl's signing, `docker load` and digests, notes for choosing a provider | 2027-01-01 |
| [website-fetching.md](website-fetching.md) | Fetching an owner-given website safely for T207: httpcore pool and network backend (the guard at connect time), what `ipaddress` calls global on 3.12, proxies, TLS name | 2026-12-07 |
