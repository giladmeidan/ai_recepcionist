// A Claude Code cloud machine cannot reach cdn.playwright.dev, so Playwright's own Chromium is not there; it has a
// Chrome of its own (T336, docs/runbooks/cloud-sessions.md). Everywhere else: undefined, Playwright's Chromium.
export const cloudBrowser =
  process.env.CLAUDE_CODE_REMOTE === "true" ? "/usr/bin/google-chrome" : undefined;
