import { createNavigation } from "next-intl/navigation";
import { routing } from "./routing";

// Locale-aware helpers around Next's navigation APIs. Add `useRouter` here when a screen needs it.
// `redirect` needs the locale passed in (`redirect({ href, locale })`).
export const { Link, usePathname, getPathname, redirect } = createNavigation(routing);
