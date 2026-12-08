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

// A link to the same page in the other locale. It names the target language in that language
// (`lang`), so a screen reader pronounces it correctly. The href is built with getPathname, so
// the link to Hebrew is `/`, not `/he`. The query string is kept. `onNavigate` runs only when Next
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
      <svg
        aria-hidden="true"
        viewBox="0 0 16 16"
        fill="none"
        stroke="currentColor"
        strokeWidth="1.5"
        strokeLinecap="round"
        strokeLinejoin="round"
        className="size-4"
      >
        <circle cx="8" cy="8" r="6.25" />
        <path d="M1.75 8h12.5M8 1.75c1.7 1.7 2.5 3.8 2.5 6.25S9.7 12.55 8 14.25C6.3 12.55 5.5 10.45 5.5 8S6.3 3.45 8 1.75z" />
      </svg>
      <span>{t(`names.${target}`)}</span>
    </Link>
  );
}

function SwitchLinkWithQuery({ className }: { className?: string }) {
  return <SwitchLink search={useSearchParams().toString()} className={className} />;
}

// `useSearchParams` in a prerendered page (`/he`, `/en`) needs a Suspense boundary, or `next build`
// fails. The fallback is the same link without the query: the prerendered HTML has it, and the
// browser adds the query after hydration. The markup is identical, so nothing shifts.
export function LocaleSwitch({ className }: { className?: string }) {
  return (
    <Suspense fallback={<SwitchLink search="" className={className} />}>
      <SwitchLinkWithQuery className={className} />
    </Suspense>
  );
}
