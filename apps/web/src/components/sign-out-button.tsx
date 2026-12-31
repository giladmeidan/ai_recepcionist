import { useTranslations } from "next-intl";
import { signOutAction } from "../auth/actions";
import { SIGN_OUT_ATTRIBUTE } from "../conversations/poller";
import { SubmitButton } from "./submit-button";

// Sign-out is a form posting to a server action: POST only, there is no GET route that signs out.
// It is drawn by the page's frame only (`HeaderFrame`, `AppSidebar`), never by a page's body: the
// frame is the same on every page that has passed `requireUser`, its error states included. It is the
// kit's quiet (`ghost`) button in both places; the sidebar passes the classes that line it up with
// the nav items.
export function SignOutButton({ locale, className }: { locale: string; className?: string }) {
  const t = useTranslations("Account");
  return (
    <form action={signOutAction} {...{ [SIGN_OUT_ATTRIBUTE]: true }}>
      <input type="hidden" name="locale" value={locale} />
      <SubmitButton
        variant="ghost"
        className={className}
        label={t("signOut")}
        pendingLabel={t("signingOut")}
      />
    </form>
  );
}
