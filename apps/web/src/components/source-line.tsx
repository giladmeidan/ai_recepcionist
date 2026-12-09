import { useFormatter, useTranslations } from "next-intl";
import { cn } from "@aibos/ui";
import type { Origin } from "../api/proposals";
import type { Source } from "../business/entries";
import { DESCRIPTION_SOURCE, INFERRED_PLACE } from "../business/receptionist-view";
import { placeOf } from "../sources/view";
import { QUOTE_SUMMARY } from "./overview-parts";

// Where a fact came from. The name, the place and the quote are from a web page or a file: plain text, each in
// a direction of its own, so a mark or a Latin address in it cannot reorder the line around it. An address is
// shown and never a link. A website's page is shown as its host and path (T207, `placeOf`).

// What a suggestion says about its source: one that was approved, or one that waits.
export type Found = Pick<
  Origin,
  "source" | "source_name" | "source_place" | "quote" | "source_date" | "source_date_kind"
>;

const ADDRESS = /^[a-z][a-z0-9+.-]*:\/\//i;

// "The website · salon.example". A suggestion the agent made from the owner's own description of the receptionist
// (T227) carries a fixed code in `source_name`; it is worded here, so every screen that names a source says it the same
// way: "from your description".
export function SourceName({ source, source_name }: Pick<Found, "source" | "source_name">) {
  const t = useTranslations("Sources");
  if (source === "interview" && source_name === DESCRIPTION_SOURCE) return <>{t("description")}</>;
  return (
    <>
      {t(source)}
      {source_name && (
        <>
          {" · "}
          <bdi>{source_name}</bdi>
        </>
      )}
    </>
  );
}

// The place in the source, its date and what it says there. Nothing when none of them is known.
export function SourceDetails({ found, className }: { found: Found; className?: string }) {
  const t = useTranslations("Sources");
  const format = useFormatter();
  const { source, source_date: day, source_date_kind: kind, quote } = found;
  // A description's suggestion keeps the names of the fields the agent guessed in `source_place` (T227): a code for
  // the receptionist's screen, never a place to show.
  const place =
    source === "interview" && found.source_place?.startsWith(INFERRED_PLACE)
      ? null
      : found.source_place;
  // A file's place is the number of its page (T206); a website's is a path or an address.
  const onPage = source === "file" && place !== null && /^[0-9]{1,4}$/.test(place);
  const address = source === "website" && place ? placeOf(place) : place;
  if (!place && !day && !quote) return null;
  return (
    <div className={cn("flex flex-col gap-1 text-small text-muted-foreground", className)}>
      {quote && (
        <blockquote
          dir="auto"
          className="border-s-2 border-accent-border ps-3 wrap-anywhere whitespace-pre-line text-foreground"
        >
          {quote}
        </blockquote>
      )}
      {place && (
        <p className="wrap-anywhere">
          {onPage ? (
            <bdi>{t("page", { page: place })}</bdi>
          ) : source === "website" ? (
            <bdi dir="ltr">{address}</bdi>
          ) : (
            <bdi dir={ADDRESS.test(place) ? "ltr" : undefined}>{place}</bdi>
          )}
        </p>
      )}
      {day && (
        <p>
          {t(kind === "document" ? "document" : "read", {
            // A document says its month and year, not a day (T209); a day read is a day.
            date: format.dateTime(new Date(`${day}T00:00:00Z`), {
              ...(kind === "document" ? { year: "numeric", month: "long" } : { dateStyle: "long" }),
              timeZone: "UTC",
            }),
          })}
        </p>
      )}
    </div>
  );
}

// The source of a fact of the Brain. `source` is who stands behind its values now, and `origin` the suggestion
// that was approved, when there is one: its quote opens. `name` is the fact's, to tell one quote from another.
export function FactSource({
  source,
  origin,
  name,
}: {
  source: Source;
  origin: Origin | null;
  name: string;
}) {
  const t = useTranslations("Sources");
  if (origin === null)
    return <p className="text-small">{t(source === "owner" ? "you" : source)}</p>;
  return (
    <div className="min-w-0 text-small">
      <p className="wrap-anywhere">
        {origin.edited ? (
          t(`edited.${origin.source}`)
        ) : (
          <SourceName source={origin.source} source_name={origin.source_name} />
        )}
      </p>
      {origin.quote ? (
        <details>
          <summary className={QUOTE_SUMMARY}>
            {t.rich("quote", { name, of: (text) => <span className="sr-only">{text}</span> })}
          </summary>
          <SourceDetails found={origin} className="pb-1" />
        </details>
      ) : (
        <SourceDetails found={origin} className="mt-1" />
      )}
    </div>
  );
}
