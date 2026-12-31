"use client";

import Link from "next/link";
import { useSearchParams } from "next/navigation";
import { Suspense } from "react";
import { useLocale, useTranslations } from "next-intl";
import { buttonVariants, cn, GlobeIcon } from "@aibos/ui";
import { keepDraft } from "../business/create-draft";
import { usePathname } from "../i18n/navigation";
import { routing } from "../i18n/routing";
import { switchHref } from "../i18n/switch-href";

// A link to the same page in the other locale. It names the target language in that language
// (`lang`), so a screen reader pronounces it correctly. The href is built with getPathname, so
// the link to Hebrew is `/`, not `/he`. The query string is kept, except an unsafe `next` (T038: see `switchHref`). `onNavigate` runs only when Next
// navigates on the client (not for a cmd-click that opens a tab): the create form then keeps what was
// typed for the same form in the other language. On any other page nothing is registered and it does
// nothing.
//
// T216: a quiet control (the kit's ghost button) with a globe before the language's name; the globe is
// decorative, so the link's name is the language alone. `className` lets the sidebar line it up with its
// items.
function SwitchLink({ search, className }: { search: string; className?: string }) {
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
      className={cn(buttonVariants({ variant: "ghost" }), "gap-2 px-3", className)}
    >
      <GlobeIcon />
      <span>{t(`names.${target}`)}</span>
    </Link>
  );
}

function SwitchLinkWithQuery({ className }: { className?: string }) {
  return <SwitchLink search={useSearchParams().toString()} className={className} />;
}

// `useSearchParams` in a prerendered page needs a Suspense boundary, or `next build` fails. No page that
// draws the switch is known to be prerendered today (`/` and `/en` were until T228); in one, the fallback,
// the same link without the query, is in the HTML and the browser adds the query after hydration. The markup
// is identical, so nothing shifts.
export function LocaleSwitch({ className }: { className?: string }) {
  return (
    <Suspense fallback={<SwitchLink search="" className={className} />}>
      <SwitchLinkWithQuery className={className} />
    </Suspense>
  );
}
