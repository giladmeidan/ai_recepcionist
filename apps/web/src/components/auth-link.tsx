import { DEFAULT_NEXT_PATH } from "../auth/next-path";
import { Link } from "../i18n/navigation";

// The link between the sign-in and the sign-up page, for the `<link>` tag of the sentence under the
// form. It keeps the person's `next` (already checked by `safeNextPath`), unless that is the
// default, so the other page ends where this one would have. It is 44 px tall (a thumb on a phone).
// Its focus ring is the global one (2 px emerald outline, 2 px offset), so it shows on a card too.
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
      className="inline-flex min-h-11 items-center rounded-sm font-medium text-primary underline underline-offset-4 hover:text-primary-hover"
    >
      {children}
    </Link>
  );
}
