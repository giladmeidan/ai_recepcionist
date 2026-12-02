import { useTranslations } from "next-intl";
import { AppShell } from "./app-shell";
import { LocaleSwitch } from "./locale-switch";

// The header and the centred column around a page: what the root layout used to put around every
// page (T073 D3). The root layout cannot keep it, because a nested layout cannot remove it, and the
// dashboard of a business has a sidebar instead. Each page group puts it around itself, and
// `frames.test.ts` fails on a page that has none or two.
//
// `useTranslations`, not `getTranslations`, so a client component (`error.tsx`) can use it too. It
// reads no cookie and no header: the home page must stay static.
export function HeaderFrame({ children }: { children: React.ReactNode }) {
  const t = useTranslations("Header");
  return (
    <AppShell productName={t("productName")} headerEnd={<LocaleSwitch />}>
      {children}
    </AppShell>
  );
}
