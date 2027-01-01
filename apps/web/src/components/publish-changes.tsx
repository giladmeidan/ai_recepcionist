import { useFormatter, useTranslations } from "next-intl";
import { Badge, Card } from "@aibos/ui";
import type { ChangeRow } from "../api/snapshots";
import { ScrollBox } from "./facts-table";
import { useLanguageNames } from "./language-names";

// What the draft changes from the live version (T307), row by row as `snapshots/changes.py` computes them: the kind,
// the item and its field, the value before and the value after. Before the first publish there is nothing to compare,
// and the screen says so; with no row at all the screen does not draw this (T363). The values are Brain text (data),
// drawn as text in their own direction.

const KIND_TONE = { added: "success", removed: "danger", changed: "warning" } as const;
// The fields whose value is a code the screen can word; free text is never looked up. A nested field is a dotted path
// (`price.kind`), worded by its catalogue name (`price_kind`).
const CODED = ["is_closed", "price_kind", "price_currency", "reply_length"];
const BRACKET = /^([^[]+)\[(.+?)\](?:\.(.+))?$/;
// The receptionist's configuration (T301, schema version 2) is worded as its own screen words it ("הגדרות המזכירה"),
// so the owner sees the same names: the switch labels, the rule conditions and actions, "as usual / message only".
const SWITCHES: Record<string, string> = {
  take_message: "message.label",
  handoff: "handoff.label",
  capture_lead: "lead.label",
  book: "book.label",
  upselling: "upselling.label",
};

function useWords() {
  const t = useTranslations("Publish.changes");
  const facts = useTranslations("Playground.facts");
  const categories = useTranslations("Categories");
  const format = useFormatter();
  const languageNames = useLanguageNames();
  const cfg = useTranslations("Receptionist.configuration");
  const receptionist = useTranslations("Receptionist");
  const inCfg = (key: string) => cfg.has(key as never);
  // A key the catalogue does not have is shown as it is (a section or a field of a newer API), never dropped.
  const known = (group: string, name: string) => {
    const key = `${group}.${name.replaceAll(".", "_")}` as Parameters<typeof t>[0];
    return t.has(key) ? t(key) : null;
  };
  const section = (name: string) =>
    name === "configuration" ? cfg("changeTitle") : (known("sections", name) ?? name);
  // `handoff_rules[complaint].action`: the list's name, the element's own key, then what of it changed.
  const field = (sectionName: string, name: string) => {
    if (sectionName === "configuration") {
      const rule = BRACKET.exec(name);
      if (rule !== null) {
        // A rule has one thing to change, its action, which the value says: the row names the case.
        const condition = `rules.conditions.${rule[2]}`;
        return inCfg(condition) ? cfg(condition as never) : name;
      }
      if (name === "outside_hours") return cfg("outside.label");
      const label = SWITCHES[name];
      return label !== undefined ? cfg(label as never) : name;
    }
    if (sectionName === "preferences" && name === "handoff_rules")
      return receptionist("handoff.label");
    const found = BRACKET.exec(name);
    if (found === null) return known("fields", name) ?? name;
    const [, list, key, rest] = found;
    const head = `${known("fields", list ?? "") ?? list} · ${key}`;
    return rest === undefined ? head : `${head}: ${known("fields", rest) ?? rest}`;
  };
  // The item of a weekday, of a date or of a policy is a code or an ISO date; of the rest it is the entry's name.
  const item = (sectionName: string, value: string) => {
    if (sectionName === "hours.weekly" && facts.has(`days.${value}` as never)) {
      return facts(`days.${value}` as never);
    }
    if (sectionName === "hours.dates" && /^\d{4}-\d{2}-\d{2}$/.test(value)) {
      return format.dateTime(new Date(`${value}T00:00:00Z`), {
        dateStyle: "medium",
        timeZone: "UTC",
      });
    }
    if (sectionName === "policies" && facts.has(`topics.${value}` as never)) {
      return facts(`topics.${value}` as never);
    }
    return value;
  };
  const value = (sectionName: string, name: string, raw: string | null) => {
    if (raw === null || raw === "") return null;
    if (sectionName === "configuration") {
      if (name === "take_message") return cfg("always");
      if (name in SWITCHES) return raw === "true" ? cfg("on") : cfg("off");
      const word = name === "outside_hours" ? `outside.options.${raw}` : `rules.actions.${raw}`;
      return inCfg(word) ? cfg(word as never) : raw;
    }
    const last = name.split(".").pop() ?? name;
    const key = `values.${raw}` as Parameters<typeof t>[0];
    if (CODED.includes(name.replaceAll(".", "_")) && t.has(key)) return t(key);
    if (last === "topic" && facts.has(`topics.${raw}` as never))
      return facts(`topics.${raw}` as never);
    if (name === "category" && categories.has(raw as never)) return categories(raw as never);
    // A price as it is said: 100 and not 100.00, and 99.90 as it is.
    if (sectionName === "services" && name.startsWith("price.") && /^\d+\.00$/.test(raw))
      return raw.slice(0, -3);
    if (name === "languages") return languageNames(raw.split(", "));
    return raw;
  };
  return { section, field, item, value };
}

function Value({ text }: { text: string | null }) {
  const t = useTranslations("Publish.changes");
  return text === null ? (
    <>
      <span aria-hidden className="text-muted-foreground">
        {t("empty")}
      </span>
      <span className="sr-only">{t("noValue")}</span>
    </>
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
  const rows = changes?.rows ?? [];
  const where = (row: ChangeRow) => (
    <>
      <span className="text-muted-foreground">{words.section(row.section)}</span>
      {row.item != null && (
        <>
          {" · "}
          <bdi className="font-medium">{words.item(row.section, row.item)}</bdi>
        </>
      )}
      <span className="block font-medium">{words.field(row.section, row.field)}</span>
    </>
  );
  return (
    <section aria-labelledby="publish-changes">
      <Card className="p-0">
        <div className="px-5 pt-4.5 pb-3.5">
          <h2 id="publish-changes" className="text-h3">
            {liveVersion === null ? t("firstTitle") : t("title", { version: liveVersion })}
          </h2>
          {rows.length > 0 && (
            <p className="text-small text-muted-foreground">{t("count", { count: rows.length })}</p>
          )}
        </div>
        {changes === null ? (
          <p className="border-t px-5 py-4 text-sm">{t("first")}</p>
        ) : (
          <>
            {/* A phone: one card a change, the value before and after under each other. */}
            <ul className="border-t sm:hidden">
              {rows.map((row, index) => (
                <li
                  key={index}
                  data-kind={row.kind}
                  className="flex flex-col gap-2 border-t px-5 py-3 first:border-t-0"
                >
                  <div className="flex items-start gap-2">
                    <Badge tone={KIND_TONE[row.kind]}>{t(`kinds.${row.kind}`)}</Badge>
                    <div className="min-w-0 text-sm">{where(row)}</div>
                  </div>
                  <dl className="grid grid-cols-[auto_1fr] gap-x-3 gap-y-1 text-sm">
                    <dt className="text-muted-foreground">{t("before")}</dt>
                    <dd>
                      <Value text={words.value(row.section, row.field, row.before ?? null)} />
                    </dd>
                    <dt className="text-muted-foreground">{t("after")}</dt>
                    <dd>
                      <Value text={words.value(row.section, row.field, row.after ?? null)} />
                    </dd>
                  </dl>
                </li>
              ))}
            </ul>
            <div className="hidden sm:block">
              <ScrollBox labelledBy="publish-changes">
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
                    {rows.map((row, index) => (
                      <tr key={index} data-kind={row.kind} className="border-t align-top">
                        <td className="px-5 py-3">
                          <Badge tone={KIND_TONE[row.kind]}>{t(`kinds.${row.kind}`)}</Badge>
                        </td>
                        <td className="px-3 py-3">{where(row)}</td>
                        <td className="px-3 py-3">
                          <Value text={words.value(row.section, row.field, row.before ?? null)} />
                        </td>
                        <td className="px-5 py-3">
                          <Value text={words.value(row.section, row.field, row.after ?? null)} />
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </ScrollBox>
            </div>
          </>
        )}
      </Card>
    </section>
  );
}
