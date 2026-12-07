"use client";

import { useLocale, useTranslations } from "next-intl";
import { Alert, buttonVariants, cn } from "@aibos/ui";
import { getPathname, usePathname } from "../i18n/navigation";
import { AllBusinessesLink } from "./all-businesses-link";
import { businessSubpath, currentItem } from "./sidebar-items";

// A page of one business could not get the business itself, so there is no sidebar to draw and no name to
// show. The layout that draws this does not know which page was asked for, so the title and the retry come
// from the path (a client component, also rendered on the server): the title is the name the sidebar has
// for that page. The link reloads the same page (a plain anchor, so every check runs again); `id` is the
// validated, lower-case id. With no sidebar the state has its own link back to the list (T073 D2). Its
// frame is the header with the account link and sign-out (`businesses/[id]/layout.tsx`; T075 D4: the
// state has no button of its own). T216: the message is the kit's danger `Alert`, with the retry at its
// end; the live region stays the paragraph inside it, so it is the message alone that is announced.
export function BusinessLoadError({ id }: { id: string }) {
  const t = useTranslations("Dashboard");
  const sidebar = useTranslations("Sidebar");
  const businesses = useTranslations("Businesses");
  const locale = useLocale();
  const pathname = usePathname();
  const item = currentItem(pathname);

  return (
    <main>
      <AllBusinessesLink />
      <h1 className="text-2xl font-medium">
        {item.path === "" ? t("errorTitle") : sidebar(item.label)}
      </h1>
      <Alert
        tone="danger"
        className="mt-4"
        actions={
          <a
            href={getPathname({ href: `/businesses/${id}${businessSubpath(pathname)}`, locale })}
            className={cn(buttonVariants({ variant: "secondary" }))}
          >
            {businesses("retry")}
          </a>
        }
      >
        <p role="alert">{t("loadError")}</p>
      </Alert>
    </main>
  );
}
