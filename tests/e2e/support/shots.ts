import path from "node:path";
import type { Page } from "@playwright/test";

// A screenshot for the task's evidence, only when `E2E_SHOTS` names a folder (`E2E_SHOTS=tasks/evidence/T206 make
// e2e E2E_ARGS='-g documents'`); a normal run takes none.
// `fullPage: false` keeps what the viewport shows, e.g. where a link to an anchor landed.
export async function shot(page: Page, name: string, fullPage = true): Promise<void> {
  const dir = process.env.E2E_SHOTS;
  if (dir === undefined || dir === "") return;
  await page.screenshot({
    path: path.resolve(__dirname, "../../..", dir, `${name}.png`),
    fullPage,
  });
}
