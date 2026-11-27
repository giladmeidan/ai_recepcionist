import { useTranslations } from "next-intl";
import { buttonVariants, cn } from "@aibos/ui";
import { Link } from "../../i18n/navigation";

export default function NotFoundPage() {
  const t = useTranslations("NotFound");

  return (
    <main className="flex-1 px-4 py-10 sm:px-6">
      <h1 className="text-2xl font-semibold">{t("title")}</h1>
      <p className="mt-2 text-muted-foreground">{t("description")}</p>
      <Link href="/" className={cn(buttonVariants({ variant: "outline" }), "mt-6")}>
        {t("home")}
      </Link>
    </main>
  );
}
