import { useTranslations } from "next-intl";
import { PageHeader } from "@aibos/ui";
import type { BusinessView } from "../api/businesses";
import type { IntegrationsView } from "../api/integrations";
import type { Notice } from "../business/calendar-callback";
import { canEdit } from "../business/labels";
import { CalendarCard } from "./integrations-calendar-card";

// "חיבורים" (T303, the design's Integrations): the header and its line about secrets, then the Google Calendar card.
// Only what the brief keeps: no phone line, no health table, no "בשלב הבא", no "חיבור ספק" (the WhatsApp card is
// T318's). Anyone in the business reads it; the owner and an administrator connect, check and disconnect.
export function IntegrationsScreen({
  business,
  view,
  notice,
}: {
  business: BusinessView;
  view: IntegrationsView;
  notice: Notice | null;
}) {
  const t = useTranslations("Integrations");
  return (
    <main className="flex flex-col gap-6">
      <PageHeader title={t("title")} description={t("lead")} />
      <div className="grid items-start gap-4 lg:grid-cols-2">
        <CalendarCard
          businessId={business.id}
          timeZone={business.time_zone}
          manage={canEdit(business.role)}
          configured={view.configured}
          card={view.google_calendar ?? null}
          notice={notice}
        />
      </div>
    </main>
  );
}
