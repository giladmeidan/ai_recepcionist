"use client";

import Link from "next/link";
import { useSearchParams } from "next/navigation";
import { Suspense } from "react";
import { useLocale, useTranslations } from "next-intl";
import { buttonVariants, cn } from "@aibos/ui";
import { usePathname } from "../i18n/navigation";
import { routing } from "../i18n/routing";
import { switchHref } from "../i18n/switch-href";

// A link to the same page in the other locale. It names the target language in that language
// (`lang`), so a screen reader pronounces it correctly. The href is built with getPathname, so
// the link to Hebrew is `/`, not `/he`. The query string is kept.
function SwitchLink({ search }: { search: string }) {
  const locale = useLocale();
  const pathname = usePathname();
  const t = useTranslations("LocaleSwitch");
  const target = routing.locales.find((candidate) => candidate !== locale) ?? routing.defaultLocale;

  return (
    <Link
      href={switchHref(pathname, search, target)}
      hrefLang={target}
      lang={target}
      className={cn(buttonVariants({ variant: "secondary" }))}
    >
      {t(`names.${target}`)}
    </Link>
  );
}

function SwitchLinkWithQuery() {
  return <SwitchLink search={useSearchParams().toString()} />;
}

// `useSearchParams` in a prerendered page (`/he`, `/en`) needs a Suspense boundary, or `next build`
// fails. The fallback is the same link without the query: the prerendered HTML has it, and the
// browser adds the query after hydration. The markup is identical, so nothing shifts.
export function LocaleSwitch() {
  return (
    <Suspense fallback={<SwitchLink search="" />}>
      <SwitchLinkWithQuery />
    </Suspense>
  );
}
