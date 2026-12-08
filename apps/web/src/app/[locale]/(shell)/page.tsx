import { useTranslations } from "next-intl";
import { buttonVariants, cn } from "@aibos/ui";
import { ChevronForwardIcon } from "../../../components/auth-icons";
import { AuthHeading } from "../../../components/auth-heading";
import { Link } from "../../../i18n/navigation";

// The signed-out home page, in the sign-in frame's panel (T217): the mark, the welcome and one line,
// then the two ways on, full width: sign in (the primary, with the forward chevron), then sign up.
export default function HomePage() {
  const t = useTranslations("Home");

  return (
    <main>
      <AuthHeading title={t("title")} description={t("description")} />
      <div className="mt-8 flex flex-col gap-3">
        <Link href="/sign-in" className={cn(buttonVariants(), "w-full")}>
          {t("signIn")}
          <ChevronForwardIcon />
        </Link>
        <Link href="/sign-up" className={cn(buttonVariants({ variant: "secondary" }), "w-full")}>
          {t("signUp")}
        </Link>
      </div>
    </main>
  );
}
