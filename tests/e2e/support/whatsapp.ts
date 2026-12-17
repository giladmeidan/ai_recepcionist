import { execFileSync } from "node:child_process";
import path from "node:path";
import { ports } from "./ports";

// A WhatsApp customer who writes to the business's number (T309): `whatsapp_customer.py` signs the webhook body with the
// local TEST app secret and posts it to the e2e API, which stores the message and queues the turn; the e2e worker answers
// it with the scripted receptionist (`e2e_worker.py`) through a fake port. The same way in as the simulator's window.
export type Customer = { id: string; phone: string | null };

// `nonce`: a second message of the same customer needs its own (each call is a new process, and the message's id would be the
// first's: the webhook would take it for a repeat).
export function customerWrites(
  account: string,
  customer: Customer,
  text: string,
  nonce?: string,
): void {
  const command = ["run", "--locked", "--all-packages", "python"];
  const status = execFileSync("uv", [...command, "tests/e2e/support/whatsapp_customer.py"], {
    cwd: path.resolve(__dirname, "../../.."),
    encoding: "utf8",
    timeout: 60_000,
    input: JSON.stringify({
      api: `http://127.0.0.1:${ports.api}`,
      account,
      customer: customer.id,
      phone: customer.phone,
      text,
      nonce,
    }),
  }).trim();
  if (status !== "200") throw new Error(`the webhook answered ${status}`);
}
