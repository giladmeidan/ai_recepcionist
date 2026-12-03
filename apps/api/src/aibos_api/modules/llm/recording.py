"""Record and replay of the provider's HTTP traffic, under the real adapter.

Replay sits in the SDK's own HTTP layer (`DefaultAsyncHttpxClient(transport=...)`), so a
replay test exercises the adapter's real request building and response parsing, not a
stored Python object. No patching, no extra dependency.

A cassette is one UTF-8 JSON file (Hebrew stored literally, every string in NFC):

    {"version": 1, "source": "recorded", "entries": [{"request": {}, "response": {}}]}

* The request is stored as method, path (query included) and the JSON body. Matching
  is on exactly those three, the body compared as parsed JSON (key order is irrelevant).
  Any change to a request therefore makes replay fail loudly instead of silently
  serving a stale answer (ADR-013); re-recording is a deliberate act.
* **No thinking is ever stored.** The three opaque fields of a thinking block (its text,
  its signature, the data of a redacted block) are replaced by a fixed word, in the
  request and in the response, so the stored request still equals the one the adapter
  builds from the stored response. A replay never reaches the provider, so it needs no
  real signature.
* **No request header is ever stored** (the API key travels in one). Response headers
  are limited to `ALLOWED_RESPONSE_HEADERS`.
* Entries are consumed in order: a second identical request needs a second entry.
* A request with no entry raises `RecordingMissing`, naming the cassette and a short
  hash of the match key, never the body.
"""

import hashlib
import json
import unicodedata
from pathlib import Path
from typing import Any

import httpx2

from aibos_api.modules.llm.errors import RecordingMissing

CASSETTE_VERSION = 1
# None of these is a secret. `retry-after*` and `x-should-retry` steer how an error
# is handled, so a recorded 429 replays as the live one behaved.
ALLOWED_RESPONSE_HEADERS = (
    "content-type",
    "request-id",
    "retry-after",
    "retry-after-ms",
    "x-should-retry",
)
# Dropped when a recorded response is rebuilt: the body is already decoded and measured.
_REBUILD_DROPS = frozenset({"content-encoding", "content-length", "transfer-encoding"})


def _nfc(value: Any) -> Any:
    if isinstance(value, str):
        return unicodedata.normalize("NFC", value)
    if isinstance(value, list):
        return [_nfc(v) for v in value]
    if isinstance(value, dict):
        return {_nfc(k): _nfc(v) for k, v in value.items()}
    return value


_SCRUBBED = "scrubbed"
_THINKING_FIELDS = {
    "thinking": "thinking",
    "redacted_thinking": "data",
    # The same text and signature, as they arrive piece by piece in a stream.
    "thinking_delta": "thinking",
    "signature_delta": "signature",
}


def scrub_thinking(value: Any) -> Any:
    """The JSON value with every thinking block's opaque fields replaced. A block of
    type `thinking` has `thinking` and `signature`; `redacted_thinking` has `data`; in a
    stream the `thinking_delta` and `signature_delta` events carry them."""
    if isinstance(value, list):
        return [scrub_thinking(v) for v in value]
    if not isinstance(value, dict):
        return value
    scrubbed = {k: scrub_thinking(v) for k, v in value.items()}
    kind = scrubbed.get("type")
    if kind in _THINKING_FIELDS:
        for name in (_THINKING_FIELDS[kind], "signature"):
            if name in scrubbed:
                scrubbed[name] = _SCRUBBED
    return scrubbed


def request_key(request: httpx2.Request) -> dict[str, Any]:
    """What a request is matched on: method, path with query, and the JSON body."""
    body: Any = None
    if request.content:
        try:
            body = scrub_thinking(_nfc(json.loads(request.content)))
        except ValueError:
            body = {
                "unparseable_body_sha256": hashlib.sha256(request.content).hexdigest()
            }
    return {
        "method": request.method.upper(),
        "path": request.url.raw_path.decode("ascii"),
        "body": body,
    }


def _canonical(key: dict[str, Any]) -> str:
    return json.dumps(key, sort_keys=True, ensure_ascii=False, separators=(",", ":"))


def short_hash(key: dict[str, Any]) -> str:
    return hashlib.sha256(_canonical(key).encode("utf-8")).hexdigest()[:8]


def scrub_event_stream(text: str) -> str:
    """A server-sent-events body with the thinking taken out of its `data:` lines. A
    line that holds none is kept byte for byte, so a stream without thinking is stored
    exactly as it came."""
    lines = []
    for line in text.split("\n"):
        if line.startswith("data:"):
            try:
                data = json.loads(line[5:])
            except ValueError:
                data = None
            if data is not None:
                scrubbed = scrub_thinking(data)
                if scrubbed != data:
                    line = "data: " + json.dumps(
                        scrubbed, ensure_ascii=False, separators=(",", ":")
                    )
        lines.append(line)
    return "\n".join(lines)


def _entry_response(response: httpx2.Response, body: bytes) -> dict[str, Any]:
    headers = {
        name: response.headers[name]
        for name in ALLOWED_RESPONSE_HEADERS
        if name in response.headers
    }
    stored: dict[str, Any] = {"status": response.status_code, "headers": headers}
    text = body.decode("utf-8")
    if "json" in response.headers.get("content-type", ""):
        try:
            stored["json"] = scrub_thinking(_nfc(json.loads(text)))
            return stored
        except ValueError:
            pass
    if "event-stream" in response.headers.get("content-type", ""):
        text = scrub_event_stream(text)
    stored["text"] = unicodedata.normalize("NFC", text)
    return stored


def _rebuild(stored: dict[str, Any]) -> httpx2.Response:
    if "json" in stored:
        content = json.dumps(stored["json"], ensure_ascii=False).encode("utf-8")
    else:
        content = stored["text"].encode("utf-8")
    return httpx2.Response(
        stored["status"], headers=stored.get("headers", {}), content=content
    )


class ReplayTransport(httpx2.AsyncBaseTransport):
    """Serves recorded responses; never touches the network."""

    def __init__(self, cassette: Path) -> None:
        self.cassette = cassette
        self._entries: list[dict[str, Any]] = []
        if cassette.exists():
            data = json.loads(cassette.read_text(encoding="utf-8"))
            self._entries = list(data["entries"])
        self._used: set[int] = set()
        self.requests_seen = 0

    async def handle_async_request(self, request: httpx2.Request) -> httpx2.Response:
        self.requests_seen += 1
        key = request_key(request)
        wanted = _canonical(key)
        for index, entry in enumerate(self._entries):
            if index not in self._used and _canonical(entry["request"]) == wanted:
                self._used.add(index)
                return _rebuild(entry["response"])
        raise RecordingMissing(
            f"no recording in cassette {self.cassette.name!r} for "
            f"{key['method']} {key['path']} (key {short_hash(key)})"
            f"{self._differs_from_closest(key)}"
        )

    def _differs_from_closest(self, key: dict[str, Any]) -> str:
        """Names (never values) of the top-level body fields that differ from the
        closest recording with the same method and path, to say why a request
        changed."""
        body = key["body"] if isinstance(key["body"], dict) else {}
        best: list[str] | None = None
        for entry in self._entries:
            stored = entry["request"]
            if (stored["method"], stored["path"]) != (key["method"], key["path"]):
                continue
            recorded = stored["body"] if isinstance(stored["body"], dict) else {}
            differing = sorted(
                name
                for name in body.keys() | recorded.keys()
                if body.get(name) != recorded.get(name)
            )
            if best is None or len(differing) < len(best):
                best = differing
        if not best:
            return ""
        return f"; differs from the closest recording in: {', '.join(best)}"


class RecordTransport(httpx2.AsyncBaseTransport):
    """Forwards to `inner`, writes the cassette. Starts from an empty cassette."""

    def __init__(
        self,
        cassette: Path,
        inner: httpx2.AsyncBaseTransport,
        *,
        source: str = "recorded",
    ) -> None:
        self.cassette = cassette
        self._inner = inner
        self._source = source
        self._entries: list[dict[str, Any]] = []
        self.requests_seen = 0

    async def handle_async_request(self, request: httpx2.Request) -> httpx2.Response:
        self.requests_seen += 1
        key = request_key(request)
        response = await self._inner.handle_async_request(request)
        body = await response.aread()
        self._entries.append(
            {"request": key, "response": _entry_response(response, body)}
        )
        self._write()
        headers = [
            (k, v)
            for k, v in response.headers.items()
            if k.lower() not in _REBUILD_DROPS
        ]
        return httpx2.Response(response.status_code, headers=headers, content=body)

    def _write(self) -> None:
        document = {
            "version": CASSETTE_VERSION,
            "source": self._source,  # "recorded", or "handbuilt" for a stand-in
            "entries": self._entries,
        }
        text = json.dumps(document, ensure_ascii=False, indent=2, sort_keys=True)
        self.cassette.parent.mkdir(parents=True, exist_ok=True)
        temporary = self.cassette.with_suffix(".json.tmp")
        temporary.write_text(text + "\n", encoding="utf-8")
        temporary.replace(self.cassette)

    async def aclose(self) -> None:
        await self._inner.aclose()
