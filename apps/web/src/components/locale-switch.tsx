"use client";

import { useLocale, useTranslations } from "next-intl";
import { buttonVariants, cn } from "@aibos/ui";
import { Link, usePathname } from "../i18n/navigation";
import { routing } from "../i18n/routing";

// A link to the same page in the other locale. It names the target language in that language
// (`lang`), so a screen reader pronounces it correctly.
export function LocaleSwitch() {
  const locale = useLocale();
  const pathname = usePathname();
  const t = useTranslations("LocaleSwitch");
  const target = routing.locales.find((candidate) => candidate !== locale) ?? routing.defaultLocale;

  return (
    <Link
      href={pathname}
      locale={target}
      hrefLang={target}
      lang={target}
      className={cn(buttonVariants({ variant: "outline" }))}
    >
      {t(`names.${target}`)}
    </Link>
  );
}
