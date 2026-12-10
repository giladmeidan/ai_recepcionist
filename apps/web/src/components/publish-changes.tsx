import { useTranslations } from "next-intl";
import { Badge, Card } from "@aibos/ui";
import type { ChangeRow } from "../api/snapshots";

// What the draft changes from the live version (T307), row by row as `snapshots/changes.py` computes them: the kind,
// the item and its field, the value before and the value after. Before the first publish there is nothing to compare,
// and the screen says so. The values are Brain text (data), drawn as text in their own direction.

const KIND_TONE = { added: "success", removed: "danger", changed: "warning" } as const;
// The fields whose value is a code the screen can word; free text is never looked up.
const CODED = ["is_closed", "price_kind", "reply_length"];

function useWords() {
  const t = useTranslations("Publish.changes");
  const facts = useTranslations("Playground.facts");
  // A key the catalogue does not have is shown as it is (a section or a field of a newer API), never dropped.
  const section = (name: string) => {
    const key = `sections.${name.replaceAll(".", "_")}` as Parameters<typeof t>[0];
    return t.has(key) ? t(key) : name;
  };
  const field = (name: string) => {
    const key = `fields.${name.replaceAll(".", "_")}` as Parameters<typeof t>[0];
    return t.has(key) ? t(key) : name;
  };
  // The item of a weekday or of a policy is a code; of the rest it is the entry's own name.
  const item = (sectionName: string, value: string) => {
    if (sectionName === "hours.weekly" && facts.has(`days.${value}` as never)) {
      return facts(`days.${value}` as never);
    }
    if (sectionName === "policies" && facts.has(`topics.${value}` as never)) {
      return facts(`topics.${value}` as never);
    }
    return value;
  };
  const value = (name: string, raw: string | null) => {
    if (raw === null) return null;
    const key = `values.${raw}` as Parameters<typeof t>[0];
    return CODED.includes(name) && t.has(key) ? t(key) : raw;
  };
  return { section, field, item, value };
}

function Value({ text }: { text: string | null }) {
  const t = useTranslations("Publish.changes");
  return text === null || text === "" ? (
    <span aria-label={t("empty")} className="text-muted-foreground">
      {t("empty")}
    </span>
  ) : (
    <bdi className="wrap-anywhere">{text}</bdi>
  );
}

export function PublishChanges({
  changes,
  liveVersion,
}: {
  // Null: nothing was published yet.
  changes: { rows: ChangeRow[] } | null;
  liveVersion: number | null;
}) {
  const t = useTranslations("Publish.changes");
  const words = useWords();
  return (
    <section aria-labelledby="publish-changes">
      <Card className="p-0">
        <div className="px-5 pt-4.5 pb-3.5">
          <h2 id="publish-changes" className="text-h3">
            {liveVersion === null ? t("firstTitle") : t("title", { version: liveVersion })}
          </h2>
          {changes !== null && changes.rows.length > 0 && (
            <p className="text-small text-muted-foreground">
              {t("count", { count: changes.rows.length })}
            </p>
          )}
        </div>
        {changes === null ? (
          <p className="border-t px-5 py-4 text-sm">{t("first")}</p>
        ) : changes.rows.length === 0 ? (
          <p className="border-t px-5 py-4 text-sm">{t("none", { version: liveVersion ?? 0 })}</p>
        ) : (
          <div className="relative overflow-x-auto border-t">
            <table className="w-full min-w-136 text-sm">
              <thead>
                <tr className="text-start text-small text-muted-foreground">
                  <th scope="col" className="px-5 py-2 text-start font-medium">
                    {t("kind")}
                  </th>
                  <th scope="col" className="px-3 py-2 text-start font-medium">
                    {t("item")}
                  </th>
                  <th scope="col" className="px-3 py-2 text-start font-medium">
                    {t("before")}
                  </th>
                  <th scope="col" className="px-5 py-2 text-start font-medium">
                    {t("after")}
                  </th>
                </tr>
              </thead>
              <tbody>
                {changes.rows.map((row, index) => (
                  <tr key={index} data-kind={row.kind} className="border-t align-top">
                    <td className="px-5 py-3">
                      <Badge tone={KIND_TONE[row.kind]}>{t(`kinds.${row.kind}`)}</Badge>
                    </td>
                    <td className="px-3 py-3">
                      <span className="text-muted-foreground">{words.section(row.section)}</span>
                      {row.item != null && (
                        <>
                          {" · "}
                          <bdi className="font-medium">{words.item(row.section, row.item)}</bdi>
                        </>
                      )}
                      <span className="block font-medium">{words.field(row.field)}</span>
                    </td>
                    <td className="px-3 py-3">
                      <Value text={words.value(row.field, row.before ?? null)} />
                    </td>
                    <td className="px-5 py-3">
                      <Value text={words.value(row.field, row.after ?? null)} />
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </Card>
    </section>
  );
}
