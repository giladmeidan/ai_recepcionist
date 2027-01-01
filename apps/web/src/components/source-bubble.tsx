import { useFormatter, useTranslations } from "next-intl";
import { buttonVariants, cn } from "@aibos/ui";
import { LIMIT_VALUES } from "../sources/limits";
import { isWebsite, saidOf, type SourceView } from "../sources/view";
import { AgentBubble } from "./setup-parts";

// What the setup agent says in the chat when a document or a website has been read, or could not be (T207, ADR-025
// decision 6): worded here, by code, from the source's row. No model writes it, so it cannot promise what the row does
// not say, and it is there again after a reload (the list of sources is read with the page). The name is a file's name
// or a host: plain text in a direction of its own, never markup or a link. The link goes to what waits for approval.
// One unit: a host is moved whole to the next line, never split at its hyphen (the sentence's full stop would start a
// line); only a name longer than the line is broken (T207 review U1).
const name = (text: React.ReactNode) => (
  <bdi className="inline-block max-w-full font-medium wrap-anywhere">{text}</bdi>
);

export function SourceBubble({ source, reviewHref }: { source: SourceView; reviewHref: string }) {
  const t = useTranslations("Setup.source");
  const doc = useTranslations("Documents");
  const site = useTranslations("Website");
  const format = useFormatter();
  const said = saidOf(source);
  if (said === null) return null;
  const website = isWebsite(source);
  const values = { name: source.name, pages: source.pages, file: name };

  return (
    <AgentBubble>
      <div className="flex flex-col gap-2">
        {said.kind === "failed" && !said.website && said.words === "failure.duplicate" ? (
          // The same bytes again: nothing went wrong, so not "I couldn't read it" (T378).
          <p>{t.rich("duplicateFile", values)}</p>
        ) : said.kind === "failed" ? (
          <>
            <p>{t.rich(website ? "failedWebsite" : "failedFile", values)}</p>
            <p>{said.website ? site(`failure.${said.words}`) : doc(said.words, LIMIT_VALUES)}</p>
          </>
        ) : (
          <>
            <p>{t.rich(website ? "readWebsite" : "readFile", values)}</p>
            <p>
              {said.kind === "nothing"
                ? t("nothing")
                : said.kinds.length > 0
                  ? t("found", {
                      kinds: format.list(
                        said.kinds.map(({ kind, count }) => t(`kinds.${kind}`, { count })),
                        { type: "conjunction", style: "long" },
                      ),
                    })
                  : t("foundTotal", { count: said.total })}
            </p>
            {website && source.pages_not_read > 0 && (
              <p>{site("notRead", { count: source.pages_not_read })}</p>
            )}
            {said.kind === "found" && (
              <a
                href={reviewHref}
                className={cn(buttonVariants({ variant: "secondary" }), "self-start")}
              >
                {t("review")}
              </a>
            )}
          </>
        )}
      </div>
    </AgentBubble>
  );
}
