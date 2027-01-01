import type { Page } from "@playwright/test";
import { callApi } from "./api";

// To the setup's last chapter, through the API.
export async function toLastChapter(page: Page, id: string) {
  const api = `/v1/businesses/${id}/onboarding/session`;
  await callApi(page, "POST", api);
  await callApi(page, "POST", `${api}/sources`, { has_sources: false });
  for (let i = 0; i < 8; i += 1) {
    const { chapter } = await callApi<{ chapter: string }>(page, "GET", api);
    if (chapter === "ready") return;
    const { next_chapter } = await callApi<{ next_chapter: string }>(
      page,
      "GET",
      `/v1/businesses/${id}/onboarding-status`,
    );
    await callApi(page, "POST", `${api}/state`, {
      from_chapter: chapter,
      to_chapter: next_chapter,
    });
  }
  throw new Error("the setup did not reach its last chapter");
}
