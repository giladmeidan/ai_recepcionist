import { useTranslations } from "next-intl";
import { buttonVariants, cn } from "@aibos/ui";
import { Link } from "../../../i18n/navigation";

export default function HomePage() {
  const t = useTranslations("Home");

  return (
    <main>
      <h1 className="text-2xl font-medium">{t("title")}</h1>
      <p className="mt-2 text-muted-foreground">{t("description")}</p>
      <div className="mt-6 flex flex-wrap gap-3">
        <Link href="/sign-in" className={cn(buttonVariants())}>
          {t("signIn")}
        </Link>
        <Link href="/sign-up" className={cn(buttonVariants({ variant: "secondary" }))}>
          {t("signUp")}
        </Link>
      </div>
    </main>
  );
}
