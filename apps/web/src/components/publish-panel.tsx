"use client";

import { useActionState, useEffect, useRef, useState } from "react";
import { useLocale, useTranslations } from "next-intl";
import { buttonVariants, Card, Checkbox, cn } from "@aibos/ui";
import { orUnavailable } from "../business/or-unavailable";
import { publishAction, type PublishState } from "../business/publish-action";
import { CueIcon, STATUS_CUE } from "./status-cue";
import { SubmitButton } from "./submit-button";

// The publish control (T307): what the owner approves is the draft with its hash, which the form sends back; the API
// publishes only a draft that still has it. The button stays disabled until every gate passed, something changed and
// the box is ticked; ticking is tied to the hash, so a draft that changed (a refused publish draws the page again with
// the new one) is a box to tick again. Not the owner: the words and no control. What came of the last attempt is in
// the two regions that are always in the page.

const START: PublishState = { status: "idle" };
const publish = orUnavailable<PublishState>(publishAction, () => ({ status: "unavailable" }));

// Whether the publish button is pressable: the owner, every gate passed, something to publish, and the box ticked for
// this very draft (a ticked box belongs to the hash it was ticked on).
export function publishEnabled(state: {
  mayPublish: boolean;
  ready: boolean;
  unchanged: boolean;
  hash: string;
  approved: string | null;
}): boolean {
  const { mayPublish, ready, unchanged, hash, approved } = state;
  return mayPublish && ready && !unchanged && approved === hash;
}

function Result({ state }: { state: PublishState }) {
  const t = useTranslations("Publish.result");
  switch (state.status) {
    case "refused":
      return t(state.refusal.reason === "changed" ? "changed" : "refused");
    case "forbidden":
    case "unavailable":
    case "error":
      return t(state.status);
    default:
      return null;
  }
}

export function PublishPanel({
  businessId,
  hash,
  nextVersion,
  first,
  ready,
  unchanged,
  mayPublish,
  playgroundHref,
}: {
  businessId: string;
  hash: string;
  nextVersion: number;
  // Nothing was published yet.
  first: boolean;
  // Every gate passed.
  ready: boolean;
  unchanged: boolean;
  mayPublish: boolean;
  playgroundHref: string;
}) {
  const t = useTranslations("Publish");
  const locale = useLocale();
  const [state, formAction] = useActionState(publish, START);
  // The hash the owner ticked for: any other draft is not approved.
  const [approved, setApproved] = useState<string | null>(null);
  const ticked = approved === hash;
  const button = useRef<HTMLButtonElement>(null);

  // The button is disabled while the action runs, and a disabled button loses focus: give it back, unless the
  // person has gone somewhere else. Not on the mount.
  useEffect(() => {
    if (state.status !== "idle" && document.activeElement === document.body) {
      button.current?.focus({ preventScroll: true });
    }
  }, [state]);

  const done = state.status === "published" || state.status === "unchanged";
  return (
    <section aria-labelledby="publish-action">
      <Card>
        <form action={formAction} className="flex flex-col gap-4">
          <input type="hidden" name="locale" value={locale} />
          <input type="hidden" name="business" value={businessId} />
          <input type="hidden" name="hash" value={hash} />
          <h2 id="publish-action" className="text-h3">
            {t("action.title", { version: nextVersion })}
          </h2>
          {!mayPublish ? (
            <p className="text-sm text-muted-foreground">{t("ownerOnly")}</p>
          ) : (
            <>
              <p className="text-sm text-muted-foreground">
                {t("action.text", { version: nextVersion })}
              </p>
              {unchanged ? (
                <p className="text-sm">{t("action.nothing")}</p>
              ) : (
                <Checkbox
                  checked={ticked}
                  disabled={!ready}
                  onChange={(event) => setApproved(event.target.checked ? hash : null)}
                  className="items-start"
                >
                  <span className="min-w-0">
                    {t(first ? "action.firstConfirm" : "action.confirm")}
                  </span>
                </Checkbox>
              )}
              {!ready && <p className="text-sm text-destructive">{t("action.blocked")}</p>}
              <div className="flex flex-wrap items-center gap-2">
                <SubmitButton
                  ref={button}
                  label={t("action.submit", { version: nextVersion })}
                  pendingLabel={t("action.pending")}
                  disabled={!publishEnabled({ mayPublish, ready, unchanged, hash, approved })}
                />
                <a
                  href={playgroundHref}
                  className={cn(buttonVariants({ variant: "secondary" }))}
                  title={t("action.tryFirst")}
                >
                  {t("action.try")}
                </a>
              </div>
            </>
          )}
          <div role="alert" className="text-sm text-destructive not-empty:mt-1">
            <Result state={state} />
          </div>
          <p role="status" className={cn(STATUS_CUE, "not-empty:mt-1")}>
            {done && <CueIcon />}
            {state.status === "published" && t("result.done", { version: state.version })}
            {state.status === "unchanged" && t("result.unchanged", { version: state.version })}
          </p>
        </form>
      </Card>
    </section>
  );
}
