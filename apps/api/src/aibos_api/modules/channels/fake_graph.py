"""A fake Graph API (T318): Meta's WhatsApp Cloud API behind `httpx.MockTransport`, so
every test runs the real adapter (`graph.py`) with no network, as `fake_google.py` does
for Google. The API and the worker use it only with `WHATSAPP_GRAPH_FAKE=1` and an
explicit `APP_ENV=local` (`Settings` refuses it otherwise), for the e2e test.

WHAT IT SERVES. `POST /<version>/<number id>/messages` (a send) and `GET
/<version>/<number id>` (the read of a number: the proof at connect, T318 step 4), on
the host `graph.facebook.com` only (another host is a connection error and a `problem`).
Its numbers and their tokens are registered with `add_number`; a bearer it does not know
is Meta's code 190 (401), a known token on another business's number is code 10 on a
send and code 100 on a read (Meta's page does not tell "no such number" from "no
permission").

IT CHECKS WHAT META WOULD, AND A LITTLE MORE. The version is the configured one; the
body holds `messaging_product: whatsapp`, `recipient_type: individual`, exactly one of
`to` (a phone) and `recipient` (a BSUID such as `IL.13491208655302741918`), and a
message of the three kinds the port has, within the limits of the reference (text 4,096;
interactive body 1,024; a button's title 20 and 3 buttons; a list's button 20, its
sections each with a REQUIRED title of at most 24, at most 10 rows in all with titles of
24 and descriptions of 72). What it refused is in `problems`, for a test to read, and
answers Meta's code 100. `allowed_recipients`, when set, plays the test number's allowed
list (code 131030).

WHAT IT RECORDS. Each accepted send in `sent`: the number id, the bearer it saw, the
recipient as `to` or as `recipient`, and the body. The bearer is there on purpose, so a
test can say which connection's token reached Meta; a fake holds no secret.

PERMISSIVE (`permissive=True`: the API's fake in the e2e test, `WHATSAPP_GRAPH_FAKE=1`,
which `Settings` refuses outside an explicit `APP_ENV=local`). Every number id of digits
is a number and the TOKEN picks the answer, so a browser test reaches each outcome with
the form alone and the fake holds no state to share. `fake-token` proves any number
(shown as `1555` and its last seven digits, "Fake Salon"); `fake-token-permission` is
code 10, `fake-token-down` a 500, `fake-token-garbage` a 200 that cannot be read; any
other token (`fake-token-refused` is the one to type) is code 190. A number id that
starts `999` is not found (code 100, subcode 33).

THE TYPING INDICATOR (T326). A POST to the same address whose body has `status` is
Meta's typing call: it must be `status: read`, a `message_id` and `typing_indicator`
`{"type": "text"}`, and is recorded in `typing` (never in `sent`), answering
`{"success": true}`; the operation name for `calls`, `fail` and `before` is `typing`.

SCRIPTED FAILURES (`fail`): per operation (`send`, `read`, `typing`), the next
`times` calls
answer `token` (190), `permission` (10), `account` (131031, a
disabled account), `parameter` (100), `recipient_not_allowed`
(131030), `window` (131047), `rate_limit` (130429), `unknown_4xx` (code 1 on a 400, Meta
may have accepted it), `unknown_5xx` (131000 on a 500), `server_error` (an empty 500),
`bad_gateway` (a 502 with an HTML page), `unreadable_200` (200 with a body that is not
JSON, the send recorded), `no_id_200` (200 without a message id, recorded), `timeout`
(raised before anything happens), `timeout_after` (the send recorded, then timed out),
`reset` (recorded, then the connection breaks), `connect_error` (nothing reached it).
`before`, when set, is awaited at the start of each call with its operation name."""

import json
import re
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from typing import Any

import httpx

__all__ = ["FakeGraph", "GraphNumber", "GraphSend", "GraphTyping"]

HOST = "graph.facebook.com"
_BSUID = re.compile(r"[A-Z]{2}\.[A-Za-z0-9]{1,128}")
_PHONE = re.compile(r"\+?[0-9]{6,20}")
_SEND = re.compile(r"/(v[0-9]+\.[0-9]+)/([0-9]+)/messages")
_READ = re.compile(r"/(v[0-9]+\.[0-9]+)/([0-9]+)")

Hook = Callable[[str], Awaitable[None]]


@dataclass
class GraphNumber:
    """A number the fake knows, and the one token that may use it."""

    number_id: str
    token: str = field(repr=False)
    display_phone_number: str = "15550001234"
    verified_name: str = "Test Number"


@dataclass(frozen=True)
class GraphSend:
    """One send the fake accepted."""

    number_id: str
    bearer: str = field(repr=False)
    to: str | None
    recipient: str | None
    body: dict[str, Any]
    message_id: str


@dataclass(frozen=True)
class GraphTyping:
    """One typing call the fake accepted."""

    number_id: str
    bearer: str = field(repr=False)
    message_id: str
    body: dict[str, Any]


@dataclass
class _Failure:
    kind: str
    times: int


@dataclass
class FakeGraph:
    version: str = "v25.0"
    numbers: dict[str, GraphNumber] = field(default_factory=dict)
    sent: list[GraphSend] = field(default_factory=list)
    typing: list[GraphTyping] = field(default_factory=list)
    # Every call, by operation name, in order (no bodies, no tokens).
    calls: list[str] = field(default_factory=list)
    # What it refused as malformed (a 400, code 100), by reason.
    problems: list[str] = field(default_factory=list)
    # None accepts every phone; a set plays the test number's allowed list.
    allowed_recipients: set[str] | None = None
    permissive: bool = False
    before: Hook | None = None
    _failures: dict[str, list[_Failure]] = field(default_factory=dict)

    # --- scripting ---

    def add_number(
        self,
        number_id: str,
        token: str,
        *,
        display_phone_number: str = "15550001234",
        verified_name: str = "Test Number",
    ) -> GraphNumber:
        number = GraphNumber(number_id, token, display_phone_number, verified_name)
        self.numbers[number_id] = number
        return number

    def fail(self, operation: str, kind: str, *, times: int = 1) -> None:
        self._failures.setdefault(operation, []).append(_Failure(kind, times))

    def transport(self) -> httpx.MockTransport:
        return httpx.MockTransport(self.handler)

    def client(self) -> httpx.AsyncClient:
        """The client the adapter takes: no proxy from the environment."""
        return httpx.AsyncClient(transport=self.transport(), trust_env=False)

    # --- the transport ---

    async def handler(self, request: httpx.Request) -> httpx.Response:
        if request.url.host != HOST or request.url.scheme != "https":
            self.problems.append("host")
            raise httpx.ConnectError("fake: only https://graph.facebook.com")
        path = request.url.path
        if request.method == "POST" and (found := _SEND.fullmatch(path)):
            if _is_typing(request):
                return await self._typing(request, found.group(1), found.group(2))
            return await self._send(request, found.group(1), found.group(2))
        if request.method == "GET" and (found := _READ.fullmatch(path)):
            return await self._read(request, found.group(1), found.group(2))
        return _error(404, 100, "Unsupported request")

    async def _begin(self, operation: str) -> _Failure | None:
        self.calls.append(operation)
        if self.before is not None:
            await self.before(operation)
        queue = self._failures.get(operation)
        if not queue:
            return None
        failure = queue[0]
        failure.times -= 1
        if failure.times <= 0:
            queue.pop(0)
        return failure

    def _bearer(self, request: httpx.Request) -> str | None:
        header = request.headers.get("authorization", "")
        return header[7:] if header.startswith("Bearer ") else None

    def _version_problem(self, version: str) -> httpx.Response | None:
        if version != self.version:
            self.problems.append("version")
            return _error(400, 2635, "You are calling a deprecated version")
        return None

    async def _read(
        self, request: httpx.Request, version: str, number_id: str
    ) -> httpx.Response:
        failure = await self._begin("read")
        if failure is not None:
            scripted = _scripted(failure.kind)
            if scripted is not None:
                return scripted
            if failure.kind == "unreadable_200":
                return httpx.Response(200, content=b"<html>ok</html>")
            if failure.kind == "no_id_200":
                return httpx.Response(200, json={"verified_name": "No id"})
        if (wrong := self._version_problem(version)) is not None:
            return wrong
        bearer = self._bearer(request)
        if self.permissive:
            return _permissive_read(bearer, number_id)
        known = {n.token for n in self.numbers.values()}
        if bearer is None or bearer not in known:
            return _error(401, 190, "Invalid OAuth access token")
        number = self.numbers.get(number_id)
        if number is None or number.token != bearer:
            return _error(400, 100, "Unsupported get request", subcode=33)
        return httpx.Response(
            200,
            json={
                "verified_name": number.verified_name,
                "code_verification_status": "VERIFIED",
                "display_phone_number": number.display_phone_number,
                "quality_rating": "GREEN",
                "id": number.number_id,
            },
        )

    async def _typing(
        self, request: httpx.Request, version: str, number_id: str
    ) -> httpx.Response:
        failure = await self._begin("typing")
        kind = None if failure is None else failure.kind
        if kind is not None and kind not in _AFTER:
            scripted = _scripted(kind)
            if scripted is not None:
                return scripted
        if (wrong := self._version_problem(version)) is not None:
            return wrong
        bearer = self._bearer(request)
        known = {n.token for n in self.numbers.values()}
        if bearer is None or bearer not in known:
            return _error(401, 190, "Invalid OAuth access token")
        number = self.numbers.get(number_id)
        if number is None or number.token != bearer:
            return _error(403, 10, "Permission denied")
        try:
            body = json.loads(request.content)
        except ValueError:
            body = None
        if not (
            isinstance(body, dict)
            and body.get("messaging_product") == "whatsapp"
            and body.get("status") == "read"
            and _within(body.get("message_id"), 1, 256)
            and body.get("typing_indicator") == {"type": "text"}
        ):
            self.problems.append("typing")
            return _error(400, 100, "Invalid parameter: typing")
        self.typing.append(GraphTyping(number_id, bearer, body["message_id"], body))
        if kind == "timeout_after":
            raise httpx.ReadTimeout("fake timeout after the effect")
        if kind == "reset":
            raise httpx.ReadError("fake connection reset after the effect")
        if kind in ("unreadable_200", "no_id_200"):
            return httpx.Response(200, content=b"<html>ok</html>")
        return httpx.Response(200, json={"success": True})

    async def _send(
        self, request: httpx.Request, version: str, number_id: str
    ) -> httpx.Response:
        failure = await self._begin("send")
        kind = None if failure is None else failure.kind
        if kind is not None and kind not in _AFTER:
            scripted = _scripted(kind)
            if scripted is not None:
                return scripted
        if (wrong := self._version_problem(version)) is not None:
            return wrong
        bearer = self._bearer(request)
        known = {n.token for n in self.numbers.values()}
        if bearer is None or bearer not in known:
            return _error(401, 190, "Invalid OAuth access token")
        number = self.numbers.get(number_id)
        if number is None or number.token != bearer:
            return _error(403, 10, "Permission denied")
        body, problem = _checked(request)
        if problem is not None or body is None:
            self.problems.append(problem or "body")
            return _error(400, 100, f"Invalid parameter: {problem}")
        phone, recipient = body.get("to"), body.get("recipient")
        if (
            phone is not None
            and self.allowed_recipients is not None
            and phone.lstrip("+") not in self.allowed_recipients
        ):
            return _error(400, 131030, "Recipient phone number not in allowed list")
        message_id = f"wamid.fakegraph.{len(self.sent) + 1}"
        self.sent.append(
            GraphSend(number_id, bearer, phone, recipient, body, message_id)
        )
        if kind == "timeout_after":
            raise httpx.ReadTimeout("fake timeout after the effect")
        if kind == "reset":
            raise httpx.ReadError("fake connection reset after the effect")
        if kind == "unreadable_200":
            return httpx.Response(200, content=b"<html>ok</html>")
        if kind == "no_id_200":
            return httpx.Response(200, json={"messaging_product": "whatsapp"})
        contact = (
            {"input": phone, "wa_id": phone.lstrip("+")}
            if phone is not None
            else {"input": recipient, "user_id": recipient}
        )
        return httpx.Response(
            200,
            json={
                "messaging_product": "whatsapp",
                "contacts": [contact],
                "messages": [{"id": message_id}],
            },
        )


# These kinds record the send first and fail after it; the others fail before it.
_AFTER = frozenset({"timeout_after", "reset", "unreadable_200", "no_id_200"})


def _is_typing(request: httpx.Request) -> bool:
    """A body with a `status` is Meta's typing call, whatever a message's text says."""
    try:
        body = json.loads(request.content)
    except ValueError:
        return False
    return isinstance(body, dict) and "status" in body


def _error(
    status: int, code: int, message: str, *, subcode: int | None = None
) -> httpx.Response:
    error: dict[str, Any] = {
        "message": f"(#{code}) {message}",
        "type": "OAuthException",
        "code": code,
        "fbtrace_id": "FAKETRACE",
    }
    if subcode is not None:
        error["error_subcode"] = subcode
    return httpx.Response(status, json={"error": error})


def _permissive_read(bearer: str | None, number_id: str) -> httpx.Response:
    """The answer of a permissive fake's read (see the module's note)."""
    match bearer:
        case "fake-token":
            pass
        case "fake-token-permission":
            return _error(403, 10, "Permission denied")
        case "fake-token-down":
            return httpx.Response(500)
        case "fake-token-garbage":
            return httpx.Response(200, content=b"<html>ok</html>")
        case _:
            return _error(401, 190, "Invalid OAuth access token")
    if number_id.startswith("999"):
        return _error(400, 100, "Unsupported get request", subcode=33)
    return httpx.Response(
        200,
        json={
            "verified_name": "Fake Salon",
            "code_verification_status": "VERIFIED",
            "display_phone_number": "1555" + number_id[-7:],
            "quality_rating": "GREEN",
            "id": number_id,
        },
    )


def _scripted(kind: str) -> httpx.Response | None:
    """The answer of a scripted failure that happens before any effect. A kind that
    records the send first (`_AFTER`) answers None here."""
    match kind:
        case "token":
            return _error(401, 190, "Access token has expired")
        case "permission":
            return _error(403, 10, "Permission denied")
        case "account":
            return _error(403, 131031, "Account has been locked")
        case "parameter":
            return _error(400, 100, "Invalid parameter")
        case "recipient_not_allowed":
            return _error(400, 131030, "Recipient phone number not in allowed list")
        case "window":
            return _error(400, 131047, "Re-engagement message")
        case "rate_limit":
            return _error(400, 130429, "Rate limit hit")
        case "unknown_4xx":
            return _error(400, 1, "An unknown error occurred")
        case "unknown_5xx":
            return _error(500, 131000, "Something went wrong")
        case "server_error":
            return httpx.Response(500)
        case "bad_gateway":
            return httpx.Response(502, content=b"<html>Bad Gateway</html>")
        case "timeout":
            raise httpx.ReadTimeout("fake timeout")
        case "connect_error":
            raise httpx.ConnectError("fake: no route")
        case _ if kind in _AFTER:
            return None
    raise ValueError(f"unknown scripted failure: {kind}")


def _checked(request: httpx.Request) -> tuple[dict[str, Any] | None, str | None]:
    """The body and None, or None and the reason it is malformed."""
    try:
        body = json.loads(request.content)
    except ValueError:
        return None, "json"
    if not isinstance(body, dict):
        return None, "json"
    if body.get("messaging_product") != "whatsapp":
        return None, "messaging_product"
    if body.get("recipient_type") != "individual":
        return None, "recipient_type"
    phone, recipient = body.get("to"), body.get("recipient")
    if (phone is None) == (recipient is None):
        return None, "to_or_recipient"
    if phone is not None and not (isinstance(phone, str) and _PHONE.fullmatch(phone)):
        return None, "to"
    if recipient is not None and not (
        isinstance(recipient, str) and _BSUID.fullmatch(recipient)
    ):
        return None, "recipient"
    kind = body.get("type")
    if kind == "text":
        text = body.get("text")
        if not (isinstance(text, dict) and _within(text.get("body"), 1, 4096)):
            return None, "text.body"
    elif kind == "interactive":
        problem = _interactive(body.get("interactive"))
        if problem is not None:
            return None, problem
    else:
        return None, "type"
    return body, None


def _within(value: object, low: int, high: int) -> bool:
    return isinstance(value, str) and low <= len(value) <= high


def _interactive(content: object) -> str | None:
    if not isinstance(content, dict):
        return "interactive"
    body = content.get("body")
    if not (isinstance(body, dict) and _within(body.get("text"), 1, 1024)):
        return "interactive.body"
    action = content.get("action")
    if not isinstance(action, dict):
        return "interactive.action"
    if content.get("type") == "button":
        buttons = action.get("buttons")
        if not (isinstance(buttons, list) and 1 <= len(buttons) <= 3):
            return "buttons"
        ids: list[str] = []
        for button in buttons:
            reply = button.get("reply") if isinstance(button, dict) else None
            if not (
                isinstance(reply, dict)
                and button.get("type") == "reply"
                and _within(reply.get("id"), 1, 256)
                and _within(reply.get("title"), 1, 20)
            ):
                return "buttons.reply"
            ids.append(reply["id"])
        return None if len(set(ids)) == len(ids) else "buttons.ids"
    if content.get("type") == "list":
        if not _within(action.get("button"), 1, 20):
            return "list.button"
        sections = action.get("sections")
        if not (isinstance(sections, list) and 1 <= len(sections) <= 10):
            return "list.sections"
        rows: list[str] = []
        for section in sections:
            if not (isinstance(section, dict) and _within(section.get("title"), 1, 24)):
                return "list.section.title"  # required, even for one section
            listed = section.get("rows")
            if not isinstance(listed, list) or not listed:
                return "list.rows"
            for row in listed:
                if not (
                    isinstance(row, dict)
                    and _within(row.get("id"), 1, 200)
                    and _within(row.get("title"), 1, 24)
                    and ("description" not in row or _within(row["description"], 1, 72))
                ):
                    return "list.row"
                rows.append(row["id"])
        if not 1 <= len(rows) <= 10 or len(set(rows)) != len(rows):
            return "list.rows"
        return None
    return "interactive.type"
