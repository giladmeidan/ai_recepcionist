import { useTranslations } from "next-intl";
import { Card } from "@aibos/ui";
import type { Waiting } from "../api/proposals";
import { canEdit } from "../business/labels";
import { formOfSuggestion, suggestionValues } from "../business/suggestion-forms";
import { seenOf, type SuggestionSet } from "../business/suggestions";
import { Frame, type BrainPage } from "./details-section";
import {
  OptionValue,
  Sources,
  SuggestionContent,
  SuggestionPill,
  useSuggestionName,
} from "./suggestion-content";
import { NotWaiting, SuggestionForm } from "./suggestion-form";

// One suggestion on a page of its own, beside its form. `one` is null when it is not among those that wait: it does
// not wait any more, or there are `more` than were read. A role that may not edit sees the suggestion only.
export function SuggestionView({
  details,
  one,
  set = null,
  more = false,
}: {
  details: BrainPage;
  one: Waiting | null;
  // The lines that say different things about the same detail (T209): saving closes them.
  set?: SuggestionSet | null;
  more?: boolean;
}) {
  const t = useTranslations("Suggestions");
  const c = useTranslations("Conflicts");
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
  const mine = set?.find((line) => line.some(({ id }) => id === one.id)) ?? [one];
  const others = (set ?? []).filter((line) => line !== mine);
  // This one's own duplicates and every other value close with it; they are named only when somebody can save.
  const alsoClose = [...mine, ...others.flat()].map(({ id }) => id).filter((id) => id !== one.id);
  return (
    <Frame title={<bdi>{name}</bdi>} text={t("pageHint")} details={details}>
      <div className="grid items-start gap-5 lg:grid-cols-2">
        <Card className="min-w-0">
          <div className="mb-4 flex items-start justify-between gap-3">
            <h2 className="text-h3">{t("found")}</h2>
            <SuggestionPill one={one} />
          </div>
          <SuggestionContent
            one={one}
            also={mine.filter(({ id }) => id !== one.id)}
            name={name}
            edits={edits}
            onPage
          />
          {others.length > 0 && (
            <section className="mt-5 border-t pt-4">
              <h3 className="text-h3">{c("otherValues")}</h3>
              {edits && <p className="text-small text-muted-foreground">{c("otherValuesHint")}</p>}
              <ul className="mt-3 flex flex-col gap-3">
                {others.map((line) => (
                  <li
                    key={line[0]!.id}
                    className="flex flex-col gap-2 rounded-lg border bg-background p-4"
                  >
                    <OptionValue one={line[0]!} hide={[]} />
                    <Sources line={line} name={name} />
                  </li>
                ))}
              </ul>
            </section>
          )}
        </Card>
        {edits && (
          <SuggestionForm
            businessId={business.id}
            proposalId={one.id}
            form={formOfSuggestion(one)}
            seen={seenOf(one)}
            values={suggestionValues(one)}
            alsoClose={alsoClose}
          />
        )}
      </div>
    </Frame>
  );
}
