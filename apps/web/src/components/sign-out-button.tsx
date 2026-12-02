import { useTranslations } from "next-intl";
import type { Button } from "@aibos/ui";
import { signOutAction } from "../auth/actions";
import { SubmitButton } from "./submit-button";

// Sign-out is a form posting to a server action: POST only, there is no GET route that signs out.
// It is drawn by the page's frame only (`HeaderFrame`, `AppSidebar`), never by a page's body: the
// frame is the same on every page that has passed `requireUser`, its error states included. The
// frame says how it looks: `ghost` (the quiet button) is the default, and the sidebar passes the
// classes that line it up with the nav items.
export function SignOutButton({
  locale,
  variant = "ghost",
  className,
}: {
  locale: string;
  variant?: React.ComponentProps<typeof Button>["variant"];
  className?: string;
}) {
  const t = useTranslations("Account");
  return (
    <form action={signOutAction}>
      <input type="hidden" name="locale" value={locale} />
      <SubmitButton
        variant={variant}
        className={className}
        label={t("signOut")}
        pendingLabel={t("signingOut")}
      />
    </form>
  );
}
