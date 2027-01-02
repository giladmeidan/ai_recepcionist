"""The one error envelope: `{"error": {"code", "message", "request_id", "details"?}}`.

`code` is stable and is what the web app translates; `message` is English text for
developers and logs. Responses never carry exception text, tracebacks or request input.
"""

from enum import StrEnum
from http import HTTPStatus
from typing import Any

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from pydantic import BaseModel
from starlette.exceptions import HTTPException as StarletteHTTPException

from aibos_api.core.correlation import HEADER, request_id_of


class ErrorCode(StrEnum):
    VALIDATION_ERROR = "validation_error"
    NOT_FOUND = "not_found"
    METHOD_NOT_ALLOWED = "method_not_allowed"
    HTTP_ERROR = "http_error"
    INTERNAL_ERROR = "internal_error"
    DATABASE_UNAVAILABLE = "database_unavailable"
    # No valid access token. One fixed message, whatever the reason, so a caller learns
    # nothing about which check failed.
    UNAUTHENTICATED = "unauthenticated"
    # The keys that check tokens could not be fetched. Not a 401: a web app must not
    # sign a user out because Auth is down.
    AUTH_UNAVAILABLE = "auth_unavailable"
    # Signed in and a member, but the role does not allow this action (`require_role`).
    FORBIDDEN = "forbidden"
    # The Brain already has a row with this key; the detail's `loc` names the field.
    DUPLICATE_ENTRY = "duplicate_entry"
    # The list is full (`brain.service`, the cap of its kind).
    ENTRY_LIMIT_REACHED = "entry_limit_reached"
    # An owner's change cannot be undone any more; the detail's `type` says why.
    UNDO_REFUSED = "undo_refused"
    # A suggestion: somebody already decided it (the detail's `type` is its status), the
    # entry is not what the caller was shown, or it is not a whole entry as it is.
    PROPOSAL_DECIDED = "proposal_decided"
    PROPOSAL_CHANGED = "proposal_changed"
    PROPOSAL_INCOMPLETE = "proposal_incomplete"
    # The Brain cannot be published; one detail per reason, `type` is the reason's code.
    PUBLISH_REFUSED = "publish_refused"
    # T105: the receptionist's chat.
    NOT_PUBLISHED = "not_published"  # nothing is live to chat with
    # T368: the draft cannot be tried (409; the details name the `document` gate's
    # reasons). Nothing was written.
    DRAFT_NOT_READY = "draft_not_ready"
    TURN_IN_PROGRESS = "turn_in_progress"  # the chat is busy with another message
    CONVERSATION_FULL = "conversation_full"  # the chat has reached its last turn
    MODEL_UNAVAILABLE = "model_unavailable"  # no model is wired into this process
    # Too many turns are running (per business, or in this process): try again shortly.
    RECEPTIONIST_BUSY = "receptionist_busy"
    # T203: the setup agent's state cannot move there from where it is (the detail's
    # `type` says why). Nothing was written.
    STATE_MOVE_REFUSED = "state_move_refused"
    # T203: the owner said there is none of something the Brain already has a value
    # for (the detail's `type` is `has_value`). Nothing was written.
    NONE_REFUSED = "none_refused"
    # T206: Storage or the job queue cannot take what an upload needs right now (503,
    # nothing was kept). The caller may try again.
    UNAVAILABLE = "unavailable"
    # T206: an uploaded document is refused, with the reason as the code
    # (`sources.limits.Refusal`; the web app says each in its own words). Nothing was
    # stored.
    FILE_EMPTY = "file_empty"
    FILE_TOO_LARGE = "file_too_large"
    FILE_TOO_LONG = "file_too_long"
    FILE_IS_IMAGE = "file_is_image"
    FILE_NO_TEXT = "file_no_text"
    FILE_ENCRYPTED = "file_encrypted"
    FILE_TYPE_UNSUPPORTED = "file_type_unsupported"
    FILE_UNREADABLE = "file_unreadable"
    # T206 review S1: a daily cap on new sources (429, nothing was stored).
    UPLOAD_LIMIT = "upload_limit"
    # T207: the address of a website is refused (400, nothing stored; the reason is
    # never in the answer, the web app says it), and one website is being read already
    # (409; the other business's, never).
    ADDRESS_INVALID = "address_invalid"
    WEBSITE_IN_PROGRESS = "website_in_progress"
    # T211: the setup agent's suggestion of how the receptionist speaks could not be
    # made (502, nothing written; the detail's `type` is the code: model_timeout,
    # budget_exhausted, ...). The owner may press the button again.
    MODEL_FAILED = "model_failed"
    # T211 review S3: one suggestion at a time per business (429, nothing was asked).
    PREFERENCES_SUGGEST_BUSY = "preferences_suggest_busy"
    # T306 (ADR-036): a simulation. One run at a time per business (409; a run that
    # nothing has moved for 30 minutes is stalled, not running), the draft cannot be
    # played (409; the details name the `document` gate's reasons), and the day's cost
    # cap (429). Nothing was written for any of them.
    SIMULATION_RUNNING = "simulation_running"
    SIMULATION_NOT_READY = "simulation_not_ready"
    SIMULATION_CAP_REACHED = "simulation_cap_reached"
    # T455 (ADR-040): the period's preview cannot be computed (a price the catalog lost,
    # items that do not fit the cycle; 409, nothing written). The detail names no value.
    BILLING_NOT_RATEABLE = "billing_not_rateable"
    # T309 (ADR-042): "שיחות". All 409, nothing was written. `not_paused`: the chat
    # is not
    # paused (never handed off, given back, or gone quiet for a day); `window_closed`:
    # the customer's last message is over 24 hours old, so nobody may write to her;
    # `already_paused`: a take-over of a chat that is paused already; `chat_over`: a
    # take-over of a chat that is not her live one (given back, or newer chat exists).
    NOT_PAUSED = "not_paused"
    WINDOW_CLOSED = "window_closed"
    ALREADY_PAUSED = "already_paused"
    CHAT_OVER = "chat_over"
    # T321 (ADR-043): the customer is blocked, so nobody writes to her from "שיחות"
    # (reply and take-over; 409, nothing written). Giving the chat back still works.
    CONTACT_BLOCKED = "contact_blocked"
    # T367: the chat's customer has no phone number to open (404).
    NO_PHONE = "no_phone"
    # T051: request limits. The body is over the cap (413, before any parsing); one
    # account used up its quota (429, with `Retry-After`); one account has the most
    # businesses it may create (409). Nothing was written for any of them.
    REQUEST_TOO_LARGE = "request_too_large"
    RATE_LIMITED = "rate_limited"
    BUSINESS_LIMIT_REACHED = "business_limit_reached"
    # T347 (ADR-046): our own diary. All 409, nothing was written. `diary_off`: the
    # business books through Google; `diary_mode_refused`: our diary cannot be switched
    # on here yet; `time_taken`: another appointment holds the time (never overridden);
    # `time_not_free`: one detail per rule it breaks, `type` is the rule;
    # `appointment_state`: it is cancelled or marked already, or has not started yet.
    DIARY_OFF = "diary_off"
    DIARY_MODE_REFUSED = "diary_mode_refused"
    # T354: a switch between Google and our diary is refused (409, nothing written).
    # Every detail's `type` is the reason (`diary.switch.SwitchReason`), and one that is
    # about an appointment ends its `loc` with the id. `diary_paused`: the diary's
    # appointments are being copied back to Google, so none can be booked or changed.
    DIARY_SWITCH_REFUSED = "diary_switch_refused"
    DIARY_PAUSED = "diary_paused"
    # T394 (409, nothing written). `waitlist_off`: the salon's waiting list is turned
    # off; `waitlist_gone`: the request a booking was saved from has ended meanwhile.
    WAITLIST_OFF = "waitlist_off"
    WAITLIST_GONE = "waitlist_gone"
    TIME_TAKEN = "time_taken"
    TIME_NOT_FREE = "time_not_free"
    APPOINTMENT_STATE = "appointment_state"
    # T351: the draft of our diary has items to check (409; one detail per item, its
    # id in `loc` and its kind as `type`): the confirm and the switch wait for them.
    DIARY_DRAFT_UNCHECKED = "diary_draft_unchecked"


class ErrorDetail(BaseModel):
    loc: list[str | int]
    msg: str
    type: str


class ErrorBody(BaseModel):
    code: ErrorCode
    message: str
    request_id: str
    details: list[ErrorDetail] | None = None


class ErrorEnvelope(BaseModel):
    error: ErrorBody


class AppError(Exception):
    """What module code raises for an expected failure. `details` is sent as it is, so
    it names fields and codes, never a value."""

    def __init__(
        self,
        code: ErrorCode,
        status_code: int,
        message: str,
        *,
        headers: dict[str, str] | None = None,
        details: list[ErrorDetail] | None = None,
    ) -> None:
        super().__init__(message)
        self.code = code
        self.status_code = status_code
        self.message = message
        self.headers = headers
        self.details = details


TOO_MANY_ERRORS = "too_many_errors"
_TOO_MANY_MESSAGE = "More errors were left out."


def cap_details(
    details: list[ErrorDetail] | None, *, max_items: int, max_chars: int
) -> list[ErrorDetail] | None:
    """T051: at most `max_items` details, then one marker saying more were left out;
    each text of a `loc` and each `msg` cut to `max_chars` (a `loc` item can be a key
    from the caller's body). Fewer and shorter ones are returned as they are."""
    if details is None:
        return None

    def cut(item: ErrorDetail) -> ErrorDetail:
        return ErrorDetail(
            loc=[x[:max_chars] if isinstance(x, str) else x for x in item.loc],
            msg=item.msg[:max_chars],
            type=item.type,
        )

    kept = [cut(item) for item in details[:max_items]]
    if len(details) > max_items:
        kept.append(ErrorDetail(loc=[], msg=_TOO_MANY_MESSAGE, type=TOO_MANY_ERRORS))
    return kept


def _response(
    request: Request,
    status_code: int,
    code: ErrorCode,
    message: str,
    *,
    details: list[ErrorDetail] | None = None,
    headers: dict[str, str] | None = None,
) -> JSONResponse:
    request_id = request_id_of(request.scope)
    # A bare app without the settings (a probe in a test) sends the details as they are.
    settings = getattr(request.app.state, "settings", None)
    if settings is not None:
        details = cap_details(
            details,
            max_items=settings.error_details_max_items,
            max_chars=settings.error_details_max_chars,
        )
    envelope = ErrorEnvelope(
        error=ErrorBody(
            code=code, message=message, request_id=request_id, details=details
        )
    )
    # Set the header here too: a 500 is built outside the request middleware.
    return JSONResponse(
        envelope.model_dump(mode="json", exclude_none=True),
        status_code=status_code,
        headers={**(headers or {}), HEADER: request_id},
    )


async def _app_error(request: Request, exc: Exception) -> JSONResponse:
    assert isinstance(exc, AppError)
    return _response(
        request,
        exc.status_code,
        exc.code,
        exc.message,
        details=exc.details,
        headers=exc.headers,
    )


def _phrase(status_code: int) -> str:
    try:
        return HTTPStatus(status_code).phrase
    except ValueError:
        return "HTTP error"


async def _http_error(request: Request, exc: Exception) -> JSONResponse:
    assert isinstance(exc, StarletteHTTPException)
    code = {404: ErrorCode.NOT_FOUND, 405: ErrorCode.METHOD_NOT_ALLOWED}.get(
        exc.status_code, ErrorCode.HTTP_ERROR
    )
    # Only a plain string detail is used as the message. Anything else (a dict, a list)
    # could carry request data, so it gets the generic phrase for the status instead.
    message = exc.detail if isinstance(exc.detail, str) else _phrase(exc.status_code)
    return _response(
        request, exc.status_code, code, message, headers=dict(exc.headers or {})
    )


async def _validation_error(request: Request, exc: Exception) -> JSONResponse:
    assert isinstance(exc, RequestValidationError)
    # Copy only loc/msg/type: Pydantic's `input` and `ctx` would echo the request body.
    errors: list[Any] = list(exc.errors())
    details = [
        ErrorDetail(loc=list(e["loc"]), msg=e["msg"], type=e["type"]) for e in errors
    ]
    return _response(
        request,
        422,
        ErrorCode.VALIDATION_ERROR,
        "Request validation failed.",
        details=details,
    )


async def _internal_error(request: Request, exc: Exception) -> JSONResponse:
    return _response(request, 500, ErrorCode.INTERNAL_ERROR, "Internal server error.")


def install_error_handlers(app: FastAPI) -> None:
    app.add_exception_handler(AppError, _app_error)
    app.add_exception_handler(StarletteHTTPException, _http_error)
    app.add_exception_handler(RequestValidationError, _validation_error)
    app.add_exception_handler(Exception, _internal_error)
