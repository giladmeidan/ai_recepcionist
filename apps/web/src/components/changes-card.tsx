import { useFormatter, useTranslations } from "next-intl";
import type { LiveVersion } from "../api/brain";
import type { BrainChange } from "../api/proposals";
import type { BusinessView } from "../api/businesses";
import { SECTION_OF } from "../business/entries";
import { canEdit } from "../business/labels";
import type { Review } from "../business/load";
import { useEntryName } from "./entry-value";
import { LastChanges } from "./undo";

const WHAT = ["added", "changed", "deleted"] as const;

// What one save changed: the section, the entries by what happened to them, and when and by whom.
function ChangeText({
  change,
  names,
  byYou,
  timeZone,
}: {
  change: BrainChange;
  // Of its entries, in their order.
  names: string[];
  byYou: boolean;
  timeZone: string;
}) {
  const t = useTranslations("Changes");
  const details = useTranslations("Details");
  const receptionist = useTranslations("Receptionist");
  const format = useFormatter();
  // The contact and the preferences are named by their section.
  const named =
    change.kind !== "location" && change.kind !== "preferences" && change.kind !== "configuration";
  return (
    <>
      <p className="text-sm font-medium">
        {change.kind === "configuration"
          ? receptionist("configuration.changeTitle")
          : details(`sections.${SECTION_OF[change.kind]}.title`)}
      </p>
      {WHAT.map((what) => {
        const of = names.filter((_, index) => change.entries[index]!.what === what);
        if (of.length === 0) return null;
        return (
          <p key={what} className="text-sm">
            <span className="text-muted-foreground">{t(what)}</span>
            {named &&
              of.map((name, index) => (
                <span key={index}>
                  {" · "}
                  <bdi>{name}</bdi>
                </span>
              ))}
          </p>
        );
      })}
      <p className="text-small text-muted-foreground">
        {format.dateTime(new Date(change.changed_at), {
          dateStyle: "long",
          timeStyle: "short",
          timeZone,
        })}
        {" · "}
        {t(byYou ? "you" : "other")}
      </p>
    </>
  );
}

// The last changes of the Brain (the API gives five), each with its undo for who may edit.
export function ChangesCard({
  business,
  live,
  review,
}: {
  business: BusinessView;
  live: LiveVersion | null;
  review: Review;
}) {
  const entryName = useEntryName();
  const edits = canEdit(business.role);
  return (
    <LastChanges
      businessId={business.id}
      changes={review.proposals.changes.map((change) => {
        const names = change.entries.map((entry) => entryName(change.kind, entry));
        return {
          id: change.change_id,
          name: names.join(", "),
          undo: !edits ? "none" : change.undoable ? "offer" : "changedAgain",
          published: live !== null && Date.parse(change.changed_at) <= Date.parse(live.created_at),
          content: (
            <ChangeText
              change={change}
              names={names}
              byYou={change.changed_by === review.userId}
              timeZone={business.time_zone}
            />
          ),
        };
      })}
    />
  );
}
