import { cleanRun } from "./admin-sql";

// Runs after the tests, passed or failed. Deletes this run's businesses and users, then asserts
// that none are left: a leak fails the run instead of piling up on the shared stack.
export default function globalTeardown(): void {
  const tag = process.env.E2E_RUN;
  if (tag === undefined) return; // setup never ran, so nothing was made
  const { businesses, users, left } = cleanRun(tag);
  if (left !== 0) throw new Error(`e2e cleanup: ${left} rows of run ${tag} are left`);
  console.log(
    `e2e cleanup: run ${tag}: removed ${users} users and ${businesses} businesses, 0 left`,
  );
}
