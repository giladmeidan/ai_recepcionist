"""A WhatsApp customer's text, as Meta would deliver it, for the e2e of "שיחות" (T309).
Test-only.

Reads one JSON object on standard input: `api` (the e2e API's address), `account` (the
business's phone_number_id), `customer` (a BSUID), `phone` (a number or null), `text`
(what she wrote) and, optionally, `nonce` (a short word that makes the message's id its
own: each call is a new process, so a second message of the same customer would
otherwise carry the first's id and the webhook would take it for a repeat, T321).
It signs a Cloud-API webhook body with the local TEST app secret
(`PayloadBuilder`) and posts it to the API's own `/v1/webhooks/whatsapp`, exactly as the
simulator's window does: the API stores the message and queues the turn, and the worker
of `make e2e` (`e2e_worker.py`) answers it. Prints the webhook's status code. It signs
with the committed test value only, so it can never sign for a real secret.
"""

import json
import sys

import httpx
from aibos_api.core.settings import LOCAL_TEST_APP_SECRET
from aibos_api.modules.channels.builder import Customer, PayloadBuilder


def main() -> None:
    asked = json.load(sys.stdin)
    api = str(asked["api"])
    if not api.startswith("http://127.0.0.1:"):
        sys.exit("whatsapp_customer: the API must be on this computer")
    who = Customer(
        user_id=str(asked["customer"]),
        phone=asked.get("phone"),
        name=asked.get("name"),
    )
    nonce = asked.get("nonce")
    prefix = f"wamid.e2e.{asked['customer']}" + (f".{nonce}" if nonce else "")
    builder = PayloadBuilder(
        LOCAL_TEST_APP_SECRET,
        str(asked["account"]),
        customer=who,
        id_prefix=prefix,
    )
    delivery = builder.deliver(builder.text(str(asked["text"])))
    sent = httpx.post(
        f"{api}/v1/webhooks/whatsapp",
        content=delivery.body,
        headers=delivery.headers,
        timeout=15,
    )
    print(sent.status_code)


if __name__ == "__main__":
    main()
