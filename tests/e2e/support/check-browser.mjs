// Exit 0 when Playwright's Chromium is installed, 1 when it is not. `make e2e` runs this first so a
// missing browser names its fix (`make setup`) instead of failing in the middle of the suite.
import { existsSync } from "node:fs";
import process from "node:process";
import { chromium } from "@playwright/test";
import { cloudBrowser } from "./cloud-browser.mts";

process.exit(existsSync(cloudBrowser ?? chromium.executablePath()) ? 0 : 1);
