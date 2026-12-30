import type { FullConfig } from "@playwright/test";
import { cleanRun, emailOf } from "./admin-sql";
import { countMessagesTo, deleteMessagesTo } from "./mailpit";

// Runs after the tests, passed or failed. Deletes this run's businesses and users, then asserts that
// none are left, and does the same for the mail the run caused (Mailpit, by a search for each
// address): a leak fails the run instead of piling up on the shared stack. The two cleanups are
// independent: one that throws does not stop the other, and both are reported.
//
// Every address that a spec makes Auth send mail to is listed here, so the cleanup is a search for that
// one address and never wider. A killed run leaves its message behind (accepted).
const MAIL_RECIPIENTS = ["recovery", "codeuser", "codeghost"];

export default async function globalTeardown(config: FullConfig): Promise<void> {
  const tag = process.env.E2E_RUN;
  if (tag === undefined) return; // setup never ran, so nothing was made

  const failures: string[] = [];
  let removed = "";

  try {
    const { businesses, users, left } = cleanRun(tag);
    if (left !== 0) failures.push(`e2e cleanup: ${left} rows of run ${tag} are left`);
    removed = `removed ${users} users and ${businesses} businesses`;
  } catch (error) {
    failures.push(`e2e cleanup of users failed: ${(error as Error).message}`);
  }

  let mail = 0;
  try {
    // Every round's address (T341): Playwright writes `--repeat-each` into the projects it runs.
    const rounds = Math.max(1, ...config.projects.map((project) => project.repeatEach));
    const addresses = MAIL_RECIPIENTS.flatMap((name) =>
      Array.from({ length: rounds }, (_, round) => emailOf(name, round)),
    );
    for (const address of addresses) {
      mail += await countMessagesTo(address);
      await deleteMessagesTo(address);
      const left = await countMessagesTo(address);
      if (left !== 0) failures.push(`e2e cleanup: ${left} mail messages of run ${tag} are left`);
    }
  } catch (error) {
    failures.push(`e2e cleanup of mail failed: ${(error as Error).message}`);
  }

  if (failures.length > 0) throw new Error(failures.join("; "));
  console.log(`e2e cleanup: run ${tag}: ${removed} and ${mail} mail messages, 0 left`);
}
