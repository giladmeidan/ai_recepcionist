"use client";

import Link from "next/link";
import { useSearchParams } from "next/navigation";
import { Suspense } from "react";
import { useLocale, useTranslations } from "next-intl";
import { buttonVariants, cn } from "@aibos/ui";
import { keepDraft } from "../business/create-draft";
import { usePathname } from "../i18n/navigation";
import { routing } from "../i18n/routing";
import { switchHref } from "../i18n/switch-href";
import { ChevronDownIcon, GlobeIcon } from "./auth-icons";

// A link to the same page in the other locale. It names the target language in that language
// (`lang`), so a screen reader pronounces it correctly. The href is built with getPathname, so
// the link to Hebrew is `/`, not `/he`. The query string is kept. `onNavigate` runs only when Next
// navigates on the client (not for a cmd-click that opens a tab): the create form then keeps what was
// typed for the same form in the other language. On any other page nothing is registered and it does
// nothing.
function SwitchLink({ search, withIcon }: { search: string; withIcon: boolean }) {
  const locale = useLocale();
  const pathname = usePathname();
  const t = useTranslations("LocaleSwitch");
  const target = routing.locales.find((candidate) => candidate !== locale) ?? routing.defaultLocale;

  return (
    <Link
      href={switchHref(pathname, search, target)}
      onNavigate={keepDraft}
      hrefLang={target}
      lang={target}
      // The design draws the globe on the left and the chevron on the right in both languages.
      dir={withIcon ? "ltr" : undefined}
      className={cn(
        buttonVariants({ variant: "secondary" }),
        withIcon &&
          "gap-2 bg-card/60 px-3.5 text-muted-foreground backdrop-blur hover:text-foreground",
      )}
    >
      {withIcon ? (
        <>
          <GlobeIcon className="size-4.5" />
          <span className="text-foreground">{t(`names.${target}`)}</span>
          <ChevronDownIcon className="size-4" />
        </>
      ) : (
        t(`names.${target}`)
      )}
    </Link>
  );
}

function SwitchLinkWithQuery({ withIcon }: { withIcon: boolean }) {
  return <SwitchLink search={useSearchParams().toString()} withIcon={withIcon} />;
}

// `useSearchParams` in a prerendered page (`/he`, `/en`) needs a Suspense boundary, or `next build`
// fails. The fallback is the same link without the query: the prerendered HTML has it, and the
// browser adds the query after hydration. The markup is identical, so nothing shifts.
//
// `withIcon` (the auth frame) adds the design's globe before the name and a chevron after it.
export function LocaleSwitch({ withIcon = false }: { withIcon?: boolean }) {
  return (
    <Suspense fallback={<SwitchLink search="" withIcon={withIcon} />}>
      <SwitchLinkWithQuery withIcon={withIcon} />
    </Suspense>
  );
}
