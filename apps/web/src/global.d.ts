import type { routing } from "./i18n/routing";
import type messages from "../messages/he.json";

// Types next-intl's `Locale` and `Messages`, so a key that is not in he.json is a tsc error.
declare module "next-intl" {
  interface AppConfig {
    Locale: (typeof routing.locales)[number];
    Messages: typeof messages;
  }
}
