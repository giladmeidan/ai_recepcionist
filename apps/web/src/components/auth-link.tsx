import { DEFAULT_NEXT_PATH } from "../auth/next-path";
import { Link } from "../i18n/navigation";

// The link between the sign-in and the sign-up page, for the `<link>` tag of the sentence under the
// form. It keeps the person's `next` (already checked by `safeNextPath`), unless that is the
// default, so the other page ends where this one would have. It is 44 px tall (a thumb on a phone),
// and its focus ring has the design's 2 px offset. `outline-hidden`, not `outline-none`: it leaves a
// transparent outline that forced-colours mode (Windows high contrast) still draws.
export function AuthLink({
  to,
  next,
  children,
}: {
  to: "/sign-in" | "/sign-up";
  next: string;
  children: React.ReactNode;
}) {
  return (
    <Link
      href={next === DEFAULT_NEXT_PATH ? to : { pathname: to, query: { next } }}
      className="inline-flex min-h-11 items-center rounded-sm font-medium text-primary underline underline-offset-4 outline-hidden hover:text-primary/80 focus-visible:ring-2 focus-visible:ring-ring focus-visible:ring-offset-2 focus-visible:ring-offset-background"
    >
      {children}
    </Link>
  );
}
