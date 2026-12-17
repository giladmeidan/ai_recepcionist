import { useTranslations } from "next-intl";
import { PageHeader } from "@aibos/ui";
import type { BusinessView } from "../api/businesses";
import type { IntegrationsView } from "../api/integrations";
import type { WhatsappView } from "../api/whatsapp";
import type { Notice } from "../business/calendar-callback";
import { canEdit } from "../business/labels";
import { CalendarCard } from "./integrations-calendar-card";
import { WhatsappCard, WhatsappLoadError } from "./integrations-whatsapp-card";

// "חיבורים" (T303, the design's Integrations): the header and its line about secrets, then the Google Calendar card
// and the WhatsApp card (T318; `whatsapp` null: its read failed, and the card says so). Only what the briefs keep: no
// phone line, no health table, no "בשלב הבא", no "חיבור ספק". Anyone in the business reads it; the owner and an administrator connect, check and disconnect.
export function IntegrationsScreen({
  business,
  view,
  whatsapp,
  notice,
}: {
  business: BusinessView;
  view: IntegrationsView;
  whatsapp: WhatsappView | null;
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
        {whatsapp === null ? (
          <WhatsappLoadError />
        ) : (
          <WhatsappCard
            businessId={business.id}
            timeZone={business.time_zone}
            manage={canEdit(business.role)}
            configured={whatsapp.configured}
            card={whatsapp.whatsapp ?? null}
          />
        )}
      </div>
    </main>
  );
}
