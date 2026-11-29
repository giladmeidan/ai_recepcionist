import { DEFAULT_NEXT_PATH } from "../auth/next-path";
import { Link } from "../i18n/navigation";

// The link between the sign-in and the sign-up page, for the `<link>` tag of the sentence under the
// form. It keeps the person's `next` (already checked by `safeNextPath`), unless that is the
// default, so the other page ends where this one would have.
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
      className="rounded-sm font-medium text-foreground underline underline-offset-4 outline-none focus-visible:ring-3 focus-visible:ring-ring"
    >
      {children}
    </Link>
  );
}
