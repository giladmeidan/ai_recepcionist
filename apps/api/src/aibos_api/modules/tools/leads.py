"""`capture_lead` (T301): a customer who wants a service and did not book.

A lead is a name, a verified phone, the service if there is one and a short note. She is
told to call it only after offering to keep the details and hearing yes (the
description, T343: a name and phone given to book had become leads nobody was offered;
no code checks the offer). Unlike
`create_booking` it needs no calendar, so it is an ordinary tool: `service.execute` runs
it in the caller's transaction with the others. Whether she may is the pinned
configuration's (`capture_lead`), checked here and not only by the caller's permissions;
under `message_only` she takes a message and nothing else outside the opening hours
(`policy.outside_hours_refusal`). One lead per phone and service in a chat: a retry, or
a reworded note, is the same call."""

import hashlib
import json

from aibos_api.modules.audit.service import AuditAction, AuditTarget
from aibos_api.modules.tools.contracts import (
    PERMISSION_CAPTURE_LEAD,
    CaptureLeadInput,
    Checked,
    ToolContext,
    ToolDefinition,
    ToolRefusal,
    ToolResult,
)
from aibos_api.modules.tools.pinned import (
    booking_permissions,
    pinned_service,
    resolve_phone,
)
from aibos_api.modules.tools.policy import outside_hours_refusal, require_hebrew

__all__ = ["CAPTURE_LEAD", "MAX_LEADS_PER_CHAT"]

MAX_LEADS_PER_CHAT = 3


def _check_capture_lead(given: CaptureLeadInput, context: ToolContext) -> Checked:
    document = context.document
    if PERMISSION_CAPTURE_LEAD not in booking_permissions(document, context.calendar):
        raise ToolRefusal("not_permitted")
    assert document is not None  # a permission needs a document
    outside_hours_refusal(document, context.now)
    require_hebrew(given.note, "text_not_hebrew")
    service = None
    if given.service_id is not None:
        service = pinned_service(document, given.service_id)
        if service is None:
            raise ToolRefusal("unknown_service")
    phone = resolve_phone(given.phone, context)
    service_id = None if service is None else str(service.id)
    wanted = json.dumps([service_id, phone], separators=(",", ":"))
    return Checked(
        key="capture_lead:" + hashlib.sha256(wanted.encode("utf-8")).hexdigest(),
        values={
            "customer_name": given.name,
            "phone": phone,
            "service_id": service_id,
            "service_name": None if service is None else service.name,
            "note": given.note,
        },
        audit={"service_id": service_id},
    )


CAPTURE_LEAD = ToolDefinition(
    name="capture_lead",
    version=1,
    description=(
        "Keep the details of a customer who wants a service of the salon and did not "
        "book (no time suits, or booking is not possible here), so that the team can "
        "follow up. Call it only after you offered to keep their details for that and "
        "they said yes: a name and a phone given for a booking are not that yes. They "
        "must have given their name and a phone number in this chat: pass the number "
        "exactly as the customer wrote it (null "
        "only if you were told the number is already known), the id of the service "
        "they want if they named one, and a short note in Hebrew for the team. Never "
        "invent or complete a name or a number. It has succeeded only when the result "
        "says so."
    ),
    input_model=CaptureLeadInput,
    output_model=ToolResult,
    permission=PERMISSION_CAPTURE_LEAD,
    idempotency="input",
    audit_action=AuditAction.LEAD_CAPTURED,
    audit_target=AuditTarget.LEAD,
    runs_in_simulation=True,
    outcome="lead_captured",
    check=_check_capture_lead,
    insert_sql=(
        "insert into public.leads (business_id, conversation_id, customer_name, "
        "phone, service_id, service_name, note) values (:business_id, "
        ":conversation_id, :customer_name, :phone, :service_id, :service_name, "
        ":note) returning id"
    ),
    # A chat keeps the details of a few customers, not of fifty (review S2).
    per_chat_limit=MAX_LEADS_PER_CHAT,
    limit_code="lead_limit",
)
