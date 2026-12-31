import { useId } from "react";
import { useLocale, useTranslations } from "next-intl";
import { Badge, type BadgeTone, Card } from "@aibos/ui";
import { secretaryStatus } from "../business/overview";
import type { DashboardData } from "../business/overview-load";
import { integrationsPath, publishPath } from "../business/sections";
import { getPathname } from "../i18n/navigation";
import { LINK } from "./overview-parts";

type Chip = { text: string; tone: BadgeTone; check?: boolean };

// Is she working (T366): the answer as a heading, the one link that fixes the first thing missing, and a chip each for
// WhatsApp, the calendar and the live version. A read that did not come says "could not check".
export function OverviewStatus({
  businessId,
  published,
  whatsapp,
  calendar,
  linked,
}: {
  businessId: string;
  // False while the setup card above already gives the next step.
  linked: boolean;
} & Pick<DashboardData, "published" | "whatsapp" | "calendar">) {
  const t = useTranslations("Dashboard");
  const locale = useLocale();
  const headingId = useId();
  const status = secretaryStatus(published === null ? null : published !== false, whatsapp);
  const fix = !linked
    ? null
    : status === "notPublished"
      ? { path: publishPath(businessId), words: "toPublish" as const }
      : status === "whatsappNone" || status === "whatsappReconnect"
        ? { path: integrationsPath(businessId), words: "toConnections" as const }
        : null;

  const unknown = (text: string): Chip => ({ text, tone: "neutral" });
  const good = (text: string): Chip => ({ text, tone: "success", check: true });
  const chips: Chip[] = [
    whatsapp === null
      ? unknown(t("chips.whatsappUnknown"))
      : whatsapp === "connected" || whatsapp === "simulator"
        ? good(t(`chips.${whatsapp}`))
        : { text: t(`chips.${whatsapp}`), tone: "warning" },
    calendar === null
      ? unknown(t("chips.calendarUnknown"))
      : calendar === "google" || calendar === "own"
        ? good(t(`chips.${calendar}`))
        : {
            text: t(`chips.${calendar}`),
            tone: calendar === "google_reconnect" ? "warning" : "neutral",
          },
    published === null
      ? unknown(t("chips.versionUnknown"))
      : published === false
        ? { text: t("chips.noVersion"), tone: "neutral" }
        : good(t("chips.version", { version: published.version })),
  ];

  return (
    <section aria-labelledby={headingId}>
      <Card className="flex flex-col gap-3 lg:flex-row lg:items-center lg:justify-between lg:gap-6">
        <div className="min-w-0">
          <h2 id={headingId} className="text-h3">
            {t(`status.${status}`)}
          </h2>
          {fix !== null && (
            <a
              href={getPathname({ href: fix.path, locale })}
              className={`mt-1 inline-flex min-h-11 items-center text-sm ${LINK}`}
            >
              {t(`status.${fix.words}`)}
            </a>
          )}
        </div>
        <ul className="flex flex-wrap gap-2">
          {chips.map((chip) => (
            <li key={chip.text}>
              <Badge tone={chip.tone} check={chip.check}>
                {chip.text}
              </Badge>
            </li>
          ))}
        </ul>
      </Card>
    </section>
  );
}
