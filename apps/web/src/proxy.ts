import createMiddleware from "next-intl/middleware";
import { routing } from "./i18n/routing";

// Next 16 renamed `middleware` to `proxy`. Auth and session refresh are added here by T007.
export default createMiddleware(routing);

export const config = {
  // Every path except /api/, /trpc/, /_next/, /_vercel/ and static files (a dot plus a known file
  // extension). Other dotted paths such as /users/jane.doe still get a locale. Add an extension here
  // when a new kind of static file goes into `public/`.
  matcher:
    "/((?!api/|trpc/|_next/|_vercel/|.*\\.(?:ico|png|jpe?g|gif|svg|webp|avif|txt|xml|json|webmanifest|css|js|map|woff2?|ttf|otf)$).*)",
};
