import createMiddleware from "next-intl/middleware";
import { routing } from "./i18n/routing";

// Next 16 renamed `middleware` to `proxy`. Auth and session refresh are added here by T007.
export default createMiddleware(routing);

export const config = {
  // Everything except /api, /trpc, /_next, /_vercel and paths with a dot (static files).
  matcher: "/((?!api|trpc|_next|_vercel|.*\\..*).*)",
};
