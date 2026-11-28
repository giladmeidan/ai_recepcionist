"use client";

import Link from "next/link";
import { useLocale, useTranslations } from "next-intl";
import { buttonVariants, cn } from "@aibos/ui";
import { getPathname, usePathname } from "../i18n/navigation";
import { routing } from "../i18n/routing";

// A link to the same page in the other locale. It names the target language in that language
// (`lang`), so a screen reader pronounces it correctly. The href is built with getPathname, so
// the link to Hebrew is `/`, not `/he`.
export function LocaleSwitch() {
  const locale = useLocale();
  const pathname = usePathname();
  const t = useTranslations("LocaleSwitch");
  const target = routing.locales.find((candidate) => candidate !== locale) ?? routing.defaultLocale;

  return (
    <Link
      href={getPathname({ href: pathname, locale: target })}
      hrefLang={target}
      lang={target}
      className={cn(buttonVariants({ variant: "outline" }))}
    >
      {t(`names.${target}`)}
    </Link>
  );
}
