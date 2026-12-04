import { useTranslations } from "next-intl";
import { Card } from "@aibos/ui";
import type { Waiting } from "../api/proposals";
import { canEdit } from "../business/labels";
import { formOfSuggestion, suggestionValues } from "../business/suggestion-forms";
import { seenOf } from "../business/suggestions";
import { Frame, type Details } from "./details-section";
import { SuggestionContent, SuggestionPill, useSuggestionName } from "./suggestion-content";
import { NotWaiting, SuggestionForm } from "./suggestion-form";

// One suggestion on a page of its own, beside its form. `one` is null when it is not among those that wait: it does
// not wait any more, or there are `more` than were read. A role that may not edit sees the suggestion only.
export function SuggestionView({
  details,
  one,
  more = false,
}: {
  details: Details;
  one: Waiting | null;
  more?: boolean;
}) {
  const t = useTranslations("Suggestions");
  const nameOf = useSuggestionName();
  const { business } = details;
  const edits = canEdit(business.role);
  if (one === null) {
    return (
      <Frame title={t("pageName")} details={details}>
        <NotWaiting businessId={business.id} more={more} />
      </Frame>
    );
  }
  const name = nameOf(one);
  return (
    <Frame title={<bdi>{name}</bdi>} text={t("pageHint")} details={details}>
      <div className="grid items-start gap-5 lg:grid-cols-2">
        <Card className="min-w-0 p-4 sm:p-5">
          <div className="mb-4 flex items-start justify-between gap-3">
            <h2 className="text-base font-medium">{t("found")}</h2>
            <SuggestionPill one={one} />
          </div>
          <SuggestionContent one={one} name={name} edits={edits} onPage />
        </Card>
        {edits && (
          <SuggestionForm
            businessId={business.id}
            proposalId={one.id}
            form={formOfSuggestion(one)}
            seen={seenOf(one)}
            values={suggestionValues(one)}
          />
        )}
      </div>
    </Frame>
  );
}
