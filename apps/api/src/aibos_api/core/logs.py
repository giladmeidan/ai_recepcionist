"""One JSON object per line on stdout, using only the standard library."""

import json
import logging
import sys
from datetime import UTC, datetime

from aibos_api.core.correlation import current_request_id

_UVICORN = ("uvicorn", "uvicorn.error", "uvicorn.access")
# `extra={"fields": {...}}` adds keys to the line but can never replace these.
_NOISY = (
    "httpx",
    "httpcore",
    "httpx2",
    "httpcore2",
    "anthropic",
    # T378: the signing library of `core/storage_s3.py` and its HTTP client log signed
    # addresses, signatures and key ids at DEBUG.
    "botocore",
    "urllib3",
)
_CORE_KEYS = frozenset({"ts", "level", "logger", "message", "request_id", "exception"})


class JsonFormatter(logging.Formatter):
    def format(self, record: logging.LogRecord) -> str:
        payload: dict[str, object] = {
            "ts": datetime.fromtimestamp(record.created, tz=UTC).isoformat(
                timespec="milliseconds"
            ),
            "level": record.levelname,
            "logger": record.name,
            "message": record.getMessage(),
        }
        request_id = current_request_id()
        if request_id is not None:
            payload["request_id"] = request_id
        fields = getattr(record, "fields", None)
        if isinstance(fields, dict):
            payload.update({k: v for k, v in fields.items() if k not in _CORE_KEYS})
        if record.exc_info:
            payload["exception"] = self.formatException(record.exc_info)
        return json.dumps(payload, default=str, ensure_ascii=False)


class _QuietLibraries(logging.Filter):
    """Drops records below WARNING from the HTTP clients and the SDKs, whatever the
    logger's own level is. Their loggers' levels can be raised after `configure_logging`
    (the SDK does it when it is imported with `ANTHROPIC_LOG=debug`), and that SDK logs
    whole request bodies, customer messages included, at DEBUG (T104)."""

    def filter(self, record: logging.LogRecord) -> bool:
        if record.levelno >= logging.WARNING:
            return True
        return not any(
            record.name == name or record.name.startswith(f"{name}.") for name in _NOISY
        )


class _StdoutHandler(logging.Handler):
    """Writes to whatever `sys.stdout` is at emit time (redirects, capture)."""

    _aibos_json = True

    def emit(self, record: logging.LogRecord) -> None:
        try:
            print(self.format(record), file=sys.stdout, flush=True)
        except (OSError, ValueError):
            self.handleError(record)


def configure_logging(level: str) -> None:
    """Route every log record, uvicorn's included, through the JSON formatter.

    Idempotent: calling it again replaces our handler instead of adding another.
    """
    root = logging.getLogger()
    for handler in [h for h in root.handlers if getattr(h, "_aibos_json", False)]:
        root.removeHandler(handler)
    handler = _StdoutHandler()
    handler.addFilter(_QuietLibraries())
    handler.setFormatter(JsonFormatter())
    root.addHandler(handler)
    root.setLevel(level)
    # Outbound HTTP clients log the full URL, query string included, at INFO. `httpx2`
    # is the client of the Anthropic SDK (and of starlette's TestClient once installed);
    # the SDK itself logs whole request bodies (prompts, tool inputs) at DEBUG (T104).
    for noisy in _NOISY:
        logging.getLogger(noisy).setLevel(logging.WARNING)

    for name in _UVICORN:
        uvicorn_logger = logging.getLogger(name)
        uvicorn_logger.handlers.clear()
        uvicorn_logger.setLevel(logging.NOTSET)  # so LOG_LEVEL decides, not uvicorn's
        uvicorn_logger.propagate = True
    # Our access line replaces uvicorn's, which would also log the query string.
    logging.getLogger("uvicorn.access").disabled = True
