import { headers } from "next/headers";
import Link from "next/link";
import { buttonVariants, cn } from "@aibos/ui";
import { AppShell } from "../components/app-shell";
import { GlobeIcon } from "../components/auth-icons";
import { NotFoundView } from "../components/not-found-view";
import { getDirection } from "../i18n/direction";
import { localeFromHeader } from "../i18n/locale";
import { catalogues } from "../i18n/messages";
import { getPathname } from "../i18n/navigation";
import { routing } from "../i18n/routing";
import { LOCALE_HEADER } from "../proxy-paths";
import { fontVariables } from "./fonts";
import "./globals.css";

// Rendered, on the server and with status 404, for a URL no route matches (`/anything`,
// `/en/anything`). It sits outside the `[locale]` layout, so it builds its own document and reads
// the locale the proxy chose from a request header. Needs `experimental.globalNotFound`.
export default async function GlobalNotFound() {
  const locale = localeFromHeader((await headers()).get(LOCALE_HEADER));
  const messages = catalogues[locale];
  const other = routing.locales.find((candidate) => candidate !== locale) ?? locale;

  return (
    <html lang={locale} dir={getDirection(locale)} className={fontVariables}>
      <head>
        <title>{messages.NotFound.pageTitle}</title>
      </head>
      <body className="flex min-h-dvh flex-col">
        <AppShell
          productName={messages.Header.productName}
          headerEnd={
            // Home page of the other language; the path of a missing page has no counterpart. It looks
            // like the language switch (T217): a ghost button with the globe.
            <Link
              href={getPathname({ href: "/", locale: other })}
              hrefLang={other}
              lang={other}
              className={cn(buttonVariants({ variant: "ghost" }), "gap-2 px-3")}
            >
              <GlobeIcon />
              <span>{messages.LocaleSwitch.names[other]}</span>
            </Link>
          }
        >
          <NotFoundView
            title={messages.NotFound.title}
            description={messages.NotFound.description}
            homeLabel={messages.NotFound.home}
            homeHref={getPathname({ href: "/", locale })}
          />
        </AppShell>
      </body>
    </html>
  );
}
