# api

FastAPI + Pydantic backend (ADR-001: a modular monolith). Python package `aibos_api`
(src layout, strict mypy, pytest). This README covers what exists today: the HTTP skeleton.

## Run it

From the repo root (any directory works; the repo-root `.env` is found from the package
location):

```sh
uv run --locked --all-packages uvicorn --factory aibos_api.app:create_app \
  --host 127.0.0.1 --port 8010
curl -si http://127.0.0.1:8010/health
```

The port is 8010 because 8000 is often taken. `create_app(settings=None)` is the factory;
tests pass their own `Settings`.

## Settings

`aibos_api.core.settings.Settings`, read with `load_settings()`:

| Variable | Values | Default |
|---|---|---|
| `APP_ENV` | any text | `local` |
| `LOG_LEVEL` | `DEBUG`, `INFO`, `WARNING`, `ERROR` | `INFO` |

The one `.env` at the repo root is the only config file. Real environment variables override
it. Keys that belong to other apps (`ANTHROPIC_API_KEY`, `SUPABASE_*`, `GOOGLE_*`) are ignored
and never declared here: the API has no use for them yet.

## Error envelope

Every error response has one shape:

```json
{"error": {"code": "not_found", "message": "Not Found", "request_id": "3f2a..."}}
```

- `code` is stable. The web app translates by `code` (Hebrew first); it never shows `message`,
  which is English text for developers and logs.
- `request_id` equals the `X-Request-ID` response header.
- `details` appears only for `validation_error`: a list of `{loc, msg, type}`. The request
  input is never echoed back.
- Unexpected exceptions give `internal_error` (500) with no exception text; the traceback is
  logged with the request ID.

| Code | Status | When |
|---|---|---|
| `validation_error` | 422 | The request body, query or path failed validation |
| `not_found` | 404 | No such route |
| `method_not_allowed` | 405 | Wrong HTTP method |
| `http_error` | the original | Any other HTTP exception, or an `AppError` using this code |
| `internal_error` | 500 | An unhandled exception |

Module code raises `AppError(code, status_code, message)` (in `aibos_api.core.errors`) for
expected failures.

For module authors: `message` and validator error text go back to the client as written. Never
put request input (names, phone numbers, field values) in a validator message, in an
`AppError` message or in an `HTTPException` detail. Only a plain-string `HTTPException`
detail is used as the message; any other detail becomes the generic phrase for the status.
Keys the client chose can still appear in a validation error's `loc`.

## Request IDs and logs

- A valid incoming `X-Request-ID` (`[A-Za-z0-9._-]`, 1 to 64 characters) is kept. Anything
  else is replaced with a new 32-character hex ID and is never logged. Every response carries
  the header, including 500s.
- Logs are one JSON object per line on stdout: `ts`, `level`, `logger`, `message`,
  `request_id` (inside a request) and `exception` (when there is one). uvicorn's loggers use
  the same format; its own access log is off.
- Each request writes one access line with `method`, `path`, `status` and `duration_ms`. The
  query string, headers and bodies are never logged. A path longer than 512 characters is cut
  and the line gets `"path_truncated": true`.
- `LOG_LEVEL` applies to every logger, uvicorn's included. `httpx` and `httpcore` stay at
  `WARNING` so outbound URLs (which may carry keys in the query string) are never logged.

## Routes

`GET /health` returns `{"status": "ok"}`. There are no other routes; Swagger, ReDoc and
`/openapi.json` are switched off (the schema will be exported offline).

## Tests

`make test` runs `apps/api/tests`. They are hermetic: they never read the real `.env`.
