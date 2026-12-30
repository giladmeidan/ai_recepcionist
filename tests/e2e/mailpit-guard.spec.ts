import { expect, test } from "@playwright/test";
import { emailOf, runTag } from "./support/admin-sql";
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
  "e2e-recovery-1-0123abcd@example.com", // a round is spelled in letters, never as a part of its own
  "e2e-recovery-0123abcd@gmail.com", // a hand-made account of the local stack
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

// T341: `--repeat-each` gives every round its own users, so a round's address is its own and still of the one shape.
test("round address: round 0 is the plain one, a later round's is its own and passes the guard", () => {
  const tag = runTag();
  expect(emailOf("recovery", 0)).toBe(`e2e-recovery-${tag}@example.com`);
  expect(emailOf("recovery", 1)).toBe(`e2e-recoveryzzb-${tag}@example.com`);
  expect(emailOf("recovery", 12)).toBe(`e2e-recoveryzzbc-${tag}@example.com`);
  expect(queryFor(emailOf("recovery", 12))).toBe(`to:"e2e-recoveryzzbc-${tag}@example.com"`);
});

test("round address: a name that could be read as another name's round is refused", () => {
  expect(() => emailOf("recoveryzzb", 0)).toThrow("test user names");
});
