import { useTranslations } from "next-intl";
import { PageHeader } from "@aibos/ui";
import type { PreferenceDefaults } from "../api/preferences";
import { canEdit } from "../business/labels";
import type { Review } from "../business/load";
import { openSuggestions } from "../business/receptionist-view";
import { storedValues } from "../business/details-forms";
import { DetailsForm } from "./details-form";
import { ConfigurationForm, type Calendar } from "./receptionist-configuration";
import type { Details } from "./details-section";
import { ReceptionistFields } from "./receptionist-fields";
import { ReceptionistProfile } from "./receptionist-profile";
import { SaveGroup } from "./receptionist-save";
import { ReceptionistSuggestions } from "./receptionist-suggestions";

// "הגדרות המזכירה" (T211): how the receptionist speaks, from the design's Config screen with what is not built left
// out. It replaces the style form of the Business Brain's preferences. A save is one change of the Brain with an
// undo, like every details form, and reaches customers at the next publish: the profile on top says so (T226). `review` is
// null when what waits could not be read; `defaults` when the two fixed texts could not.
export function ReceptionistSettings({
  details,
  review,
  defaults,
  approved,
  calendar = details.brain.calendar,
}: {
  details: Details;
  review: Review | null;
  defaults: PreferenceDefaults | null;
  approved: boolean;
  // What is behind booking (T301): the API says (`brain.calendar`); a test of the markup can name it.
  calendar?: Calendar;
}) {
  const t = useTranslations("Receptionist");
  const { business, brain, live } = details;
  const edits = canEdit(business.role);
  return (
    <main className="flex flex-col gap-5">
      <PageHeader title={t("title")} description={edits ? t("intro") : t("readOnly")} />
      <ReceptionistProfile
        saved={brain.preferences}
        configuration={brain.configuration}
        live={live}
        changes={review?.proposals.changes ?? null}
        edits={edits}
      />
      <SaveGroup businessId={business.id} readOnly={!edits}>
        <ConfigurationForm
          businessId={business.id}
          stored={storedValues("configuration", brain)!}
          readOnly={!edits}
          calendar={calendar}
        />
        <ReceptionistSuggestions
          businessId={business.id}
          edits={edits}
          open={openSuggestions(review?.proposals.waiting ?? [], brain, defaults)}
          approved={approved && edits}
          reviewFailed={review === null}
        />
        <DetailsForm
          form="preferences"
          businessId={business.id}
          stored={storedValues("preferences", brain)!}
          readOnly={!edits}
          fields={ReceptionistFields}
        />
      </SaveGroup>
    </main>
  );
}
