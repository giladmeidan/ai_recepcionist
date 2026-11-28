import { createNavigation } from "next-intl/navigation";
import { routing } from "./routing";

// Locale-aware helpers around Next's navigation APIs. Add `redirect` or `useRouter` here when a
// screen needs them.
export const { Link, usePathname, getPathname } = createNavigation(routing);
