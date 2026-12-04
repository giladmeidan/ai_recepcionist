import { useLocale, useTranslations } from "next-intl";
import type { BusinessView } from "../api/businesses";
import type { Proposals, Waiting } from "../api/proposals";
import { canEdit } from "../business/labels";
import { suggestionPath } from "../business/sections";
import { groupsOf, isCritical, mayGoInBulk, seenOf } from "../business/suggestions";
import { getPathname } from "../i18n/navigation";
import { CHANGES_ID, FACTS_ID } from "./overview-parts";
import { SuggestionContent, SuggestionPill, useSuggestionName } from "./suggestion-content";
import { WaitingList } from "./waiting-list";

// What each suggestion is called here. Those of one name (from a page and from a file, say) are told apart by number,
// so no two buttons have one name.
function useTitles(waiting: readonly Waiting[]): Map<string, string> {
  const t = useTranslations("Suggestions");
  const nameOf = useSuggestionName();
  const same = new Map<string, Waiting[]>();
  for (const one of waiting) {
    const name = nameOf(one);
    same.set(name, [...(same.get(name) ?? []), one]);
  }
  return new Map(
    [...same].flatMap(([name, ones]) =>
      ones.map(({ id }, index) => {
        const of = { name, index: index + 1, count: ones.length };
        return [id, ones.length === 1 ? name : t("one", of)] as const;
      }),
    ),
  );
}

// The suggestions that wait, in the groups of ADR-010. Each says everything a decision needs. The words are made
// here and the choosing and deciding are `waiting-list.tsx`. A role that may not edit sees the same, with no control.
export function WaitingSuggestions({
  business,
  proposals,
  approved,
}: {
  business: BusinessView;
  proposals: Pick<Proposals, "waiting" | "more" | "changes">;
  // One was just approved on its own page.
  approved: boolean;
}) {
  const t = useTranslations("Suggestions");
  const page = useTranslations();
  const locale = useLocale();
  const { waiting, more, changes } = proposals;
  const edits = canEdit(business.role);
  const titles = useTitles(waiting);
  const total = waiting.length;
  return (
    <WaitingList
      businessId={business.id}
      edits={edits}
      approved={approved && edits}
      count={total === 0 ? null : t(more ? "countMore" : "count", { count: total })}
      intro={total === 0 ? t("empty") : t(edits ? "hint" : "hintReadOnly")}
      more={more ? t("more", { count: total }) : null}
      further={
        total === 0
          ? []
          : [
              { id: FACTS_ID, title: page("Details.sectionsTitle") },
              ...(changes.length > 0 ? [{ id: CHANGES_ID, title: page("Changes.title") }] : []),
            ]
      }
      groups={groupsOf(waiting).map(({ group, sets }) => ({
        group,
        title: t(`groups.${group}`),
        count: t("count", { count: sets.flat().length }),
        critical: isCritical(group),
        sets: sets.map((set) => ({
          differ: set.length > 1 ? t("differ", { count: set.length }) : null,
          rows: set.map((one) => {
            const title = titles.get(one.id)!;
            return {
              id: one.id,
              title,
              seen: seenOf(one),
              whole: one.after !== null,
              bulk: mayGoInBulk(one),
              href: getPathname({ href: suggestionPath(business.id, one.id), locale }),
              pill: <SuggestionPill one={one} />,
              content: (
                <SuggestionContent
                  one={one}
                  name={title}
                  edits={edits}
                  differShown={set.length > 1}
                />
              ),
            };
          }),
        })),
      }))}
    />
  );
}
