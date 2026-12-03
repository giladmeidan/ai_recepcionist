import type { Page } from "@playwright/test";

// What a form on another site would send: the next posts to `url` go out with a foreign `Origin` and the
// browser's own cookies. The browser keeps its own `Origin` when a route is continued with another one,
// so the post is sent by `route.fetch`. Returns the statuses answered so far; undo with
// `page.unroute(url)`.
export async function postFromForeignOrigin(page: Page, url: string): Promise<number[]> {
  const statuses: number[] = [];
  await page.route(url, async (route) => {
    const headers = { ...(await route.request().allHeaders()), origin: "http://evil.example" };
    const response = await route.fetch({ headers });
    statuses.push(response.status());
    await route.fulfill({ response });
  });
  return statuses;
}
