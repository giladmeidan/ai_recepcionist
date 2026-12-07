import { useLocale, useTranslations } from "next-intl";
import { buttonVariants, cn } from "@aibos/ui";
import { Link } from "../i18n/navigation";
import { AppShell } from "./app-shell";
import { LocaleSwitch } from "./locale-switch";
import { SignOutButton } from "./sign-out-button";

// The header and the centred column around a page: what the root layout used to put around every
// page (T073 D3). The root layout cannot keep it, because a nested layout cannot remove it, and the
// dashboard of a business has a sidebar instead. Each page group puts it around itself, and
// `frames.test.ts` fails on a page that has none or two.
//
// `account` (T075 D2/D3) is the caller saying "this page has passed `requireUser`": `"link"` adds the
// link to the account and the sign-out button before the language switch, `"current"` is the same on
// `/account` itself (the link is `aria-current="page"`). Without it the header is T073's, exactly.
// The frame never looks for a session: that would put a cookie read in every page's frame and make
// the home page dynamic. So a signed-in person on `/` or a 404 sees no entries (accepted), and a
// page that returns an error state inside its layout's frame needs no prop of its own, but a layout
// or page that builds its own frame for an error state must pass it, or the owner cannot leave
// (`account-entries.test.ts` lists who passes it; each file's test checks every branch).
//
// `useTranslations`, not `getTranslations`, so a client component (`error.tsx`) can use it too. It
// reads no cookie and no header: the home page must stay static.
//
// `look="auth"` is the sign-in and recovery pages' frame (see `AppShell`), with the language switch
// in its bordered form with the globe. `look="app"` is the signed-in list's frame in the same style:
// the account entries are quiet text buttons and the switch has the globe.
// The app look's account entries: muted text that lights up on hover, a little narrower on a phone.
const QUIET_ENTRY =
  "px-3 text-muted-foreground hover:bg-card/70 hover:text-foreground sm:px-4 focus-visible:text-foreground";

export function HeaderFrame({
  account,
  look = "default",
  children,
}: {
  account?: "link" | "current";
  look?: "default" | "auth" | "app";
  children: React.ReactNode;
}) {
  const t = useTranslations("Header");
  const locale = useLocale();
  const entries = useTranslations("Account");

  // The three controls are one group: when it does not fit beside the name (390 px) the header's row
  // wraps and the group goes whole to a second row, in the same order as the markup, so Tab follows
  // what is seen (no `order-*`).
  const end =
    account === undefined ? (
      <LocaleSwitch withIcon={look === "auth"} />
    ) : (
      <div
        className={cn("flex flex-wrap items-center", look === "app" ? "gap-1 sm:gap-2" : "gap-2")}
      >
        <Link
          href="/account"
          aria-current={account === "current" ? "page" : undefined}
          className={cn(
            buttonVariants({ variant: "ghost" }),
            look === "app" && QUIET_ENTRY,
            // The current page looks like the sidebar's current item (colours only, the box is the same).
            account === "current" && "bg-accent-faint text-foreground hover:bg-accent-faint",
          )}
        >
          {entries("title")}
        </Link>
        <SignOutButton locale={locale} className={look === "app" ? QUIET_ENTRY : undefined} />
        <LocaleSwitch withIcon={look === "app"} />
      </div>
    );

  return (
    <AppShell
      productName={t("productName")}
      headerEnd={end}
      wrapHeaderEnd={account !== undefined}
      look={look}
    >
      {children}
    </AppShell>
  );
}
