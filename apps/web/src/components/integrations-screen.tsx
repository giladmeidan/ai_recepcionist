import { useTranslations } from "next-intl";
import { PageHeader } from "@aibos/ui";
import type { BusinessView } from "../api/businesses";
import type { DiaryMode } from "../api/diary";
import type { DraftStatus } from "../api/diary-draft";
import type { IntegrationsView } from "../api/integrations";
import type { WhatsappView } from "../api/whatsapp";
import type { Notice } from "../business/calendar-callback";
import { canEdit } from "../business/labels";
import { CalendarCard } from "./integrations-calendar-card";
import { CalendarChoice } from "./integrations-calendar-choice";
import { WhatsappCard, WhatsappLoadError } from "./integrations-whatsapp-card";

// "חיבורים" (T303, the design's Integrations): the header and its line about secrets, then the Google Calendar card
// and the WhatsApp card (T318; `whatsapp` null: its read failed, and the card says so). Only what the briefs keep: no
// phone line, no health table, no "בשלב הבא", no "חיבור ספק". Anyone in the business reads it; the owner and an administrator connect, check and disconnect.
export function IntegrationsScreen({
  business,
  view,
  whatsapp,
  notice,
  diary = null,
}: {
  business: BusinessView;
  view: IntegrationsView;
  whatsapp: WhatsappView | null;
  notice: Notice | null;
  // Google or our diary (T348): given only in the local setup, to who may switch. `mode` null: it could not be read;
  // `draft` (T351) null the same.
  diary?: { mode: DiaryMode | null; paused?: boolean; draft: DraftStatus | null } | null;
}) {
  const t = useTranslations("Integrations");
  const calendar = {
    businessId: business.id,
    timeZone: business.time_zone,
    manage: canEdit(business.role),
    configured: view.configured,
    card: view.google_calendar ?? null,
    notice,
  };
  const number =
    whatsapp === null ? (
      <WhatsappLoadError wide={diary !== null} />
    ) : (
      <WhatsappCard
        businessId={business.id}
        timeZone={business.time_zone}
        manage={canEdit(business.role)}
        configured={whatsapp.configured}
        card={whatsapp.whatsapp ?? null}
        wide={diary !== null}
      />
    );
  return (
    <main className="flex flex-col gap-8">
      <PageHeader title={t("title")} description={t("lead")} />
      {diary === null ? (
        <div className="grid items-start gap-4 lg:grid-cols-2">
          <CalendarCard {...calendar} />
          {number}
        </div>
      ) : (
        <>
          <CalendarChoice
            businessId={business.id}
            mode={diary.mode}
            paused={diary.paused}
            draft={diary.draft}
            google={calendar}
          />
          <section aria-labelledby="customer-channel" className="flex flex-col gap-4">
            <h2 id="customer-channel" className="text-h2 text-foreground">
              {t("channel")}
            </h2>
            {number}
          </section>
        </>
      )}
    </main>
  );
}
