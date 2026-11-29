import { useTranslations } from "next-intl";
import { signOutAction } from "../auth/actions";
import { SubmitButton } from "./submit-button";

// Sign-out is a form posting to a server action: POST only, there is no GET route that signs out.
export function SignOutButton({ locale }: { locale: string }) {
  const t = useTranslations("Account");
  return (
    <form action={signOutAction}>
      <input type="hidden" name="locale" value={locale} />
      <SubmitButton variant="secondary" label={t("signOut")} pendingLabel={t("signingOut")} />
    </form>
  );
}
