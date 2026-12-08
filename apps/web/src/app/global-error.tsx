"use client";

import { usePathname } from "next/navigation";
import { AppShell } from "../components/app-shell";
import { ErrorView } from "../components/error-view";
import { getDirection } from "../i18n/direction";
import { localeFromPathname } from "../i18n/locale";
import { catalogues } from "../i18n/messages";
import { getPathname } from "../i18n/navigation";
import { fontVariables } from "./fonts";
import "./globals.css";

// Shown when the `[locale]` layout itself fails, where `error.tsx` cannot help. It replaces the
// whole document, so there is no next-intl provider: the catalogue is imported directly and the
// locale comes from the URL. Next's metadata (so the `app/icon.svg` favicon) does not reach a client
// `global-error`, so the document links the icon itself; `/icon.svg` is where Next serves that file.
export default function GlobalError({ reset }: { error: Error; reset: () => void }) {
  const locale = localeFromPathname(usePathname());
  const messages = catalogues[locale];

  return (
    <html lang={locale} dir={getDirection(locale)} className={fontVariables}>
      <head>
        <link rel="icon" href="/icon.svg" type="image/svg+xml" sizes="any" />
      </head>
      <body className="flex min-h-dvh flex-col">
        <AppShell productName={messages.Header.productName}>
          <ErrorView
            title={messages.Error.title}
            description={messages.Error.description}
            retryLabel={messages.Error.retry}
            homeLabel={messages.Error.home}
            homeHref={getPathname({ href: "/", locale })}
            onRetry={reset}
          />
        </AppShell>
      </body>
    </html>
  );
}
