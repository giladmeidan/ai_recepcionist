import { randomBytes } from "node:crypto";
import { sweepStale } from "./admin-sql";

// Makes this run's tag (tests read it from process.env, as Playwright documents) and removes the
// users and businesses of earlier runs that were killed before they cleaned up.
export default function globalSetup(): void {
  process.env.E2E_RUN = randomBytes(4).toString("hex");
  sweepStale();
}
