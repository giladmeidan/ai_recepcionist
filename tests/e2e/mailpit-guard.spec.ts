import { expect, test } from "@playwright/test";
import { countMessagesTo, deleteMessagesTo, queryFor, recoveryLinkTo } from "./support/mailpit";

// T092 Q3. The Mailpit helper works on one address and refuses anything that is not the shape
// `emailOf` makes, so an empty or wide query can never be sent: an empty `to:` matches every message,
// and a delete with it would empty the mailbox for everybody. These make no request to Mailpit: the
// guard throws first.
const BAD = [
  "",
  "e2e-",
  "x@y.com",
  "e2e-recovery-ABCDEF12@example.com", // the tag is lowercase hex
  "a@example.com",
];

for (const address of BAD) {
  test(`mailpit guard: refuses ${JSON.stringify(address)}`, async () => {
    expect(() => queryFor(address)).toThrow("not an e2e test address");
    await expect(countMessagesTo(address)).rejects.toThrow("not an e2e test address");
    await expect(deleteMessagesTo(address)).rejects.toThrow("not an e2e test address");
    await expect(recoveryLinkTo(address)).rejects.toThrow("not an e2e test address");
  });
}

test("mailpit guard: accepts the shape emailOf makes, and builds a query for that one address", () => {
  expect(queryFor("e2e-recovery-0123abcd@example.com")).toBe(
    'to:"e2e-recovery-0123abcd@example.com"',
  );
});
