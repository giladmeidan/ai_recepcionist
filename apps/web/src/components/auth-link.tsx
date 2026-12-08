import { DEFAULT_NEXT_PATH } from "../auth/next-path";
import { Link } from "../i18n/navigation";

// The link between the sign-in and the sign-up page, for the `<link>` tag of the sentence under the
// form, and the one from sign-in to "forgot your password" (T092 D12, which passes the default `next`
// so none is added: there is no `next` in the recovery flow). It keeps the person's `next` (already checked by `safeNextPath`), unless that is the
// default, so the other page ends where this one would have. The link is inline, so its focus ring
// (the global one: 2 px cobalt outline, 2 px offset) hugs the word instead of a 44 px tall box that
// touches the sentence before it; `mx-1` leaves room for the ring beside the neighbouring text. The
// 44 px tap target (a thumb on a phone) is an invisible `::after` that reaches 14 px above and below
// the word and 4 px to each side. T217: cobalt, like every link in running text (design system, section 14).
export function AuthLink({
  to,
  next,
  children,
}: {
  to: "/sign-in" | "/sign-up" | "/forgot-password";
  next: string;
  children: React.ReactNode;
}) {
  return (
    <Link
      href={next === DEFAULT_NEXT_PATH ? to : { pathname: to, query: { next } }}
      className="relative mx-1 rounded-sm font-medium text-brand underline underline-offset-4 after:absolute after:-inset-x-1 after:-inset-y-3.5 after:content-[''] hover:text-brand-hover"
    >
      {children}
    </Link>
  );
}
