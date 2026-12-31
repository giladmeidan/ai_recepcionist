"use client";

import { useActionState, useEffect, useRef, useState } from "react";
import { useLocale, useTranslations } from "next-intl";
import { buttonVariants, Card, Checkbox, cn } from "@aibos/ui";
import { orUnavailable } from "../business/or-unavailable";
import { publishAction, type PublishState } from "../business/publish-action";
import { CueIcon, STATUS_CUE } from "./status-cue";
import { SubmitButton } from "./submit-button";

// The publish control (T307): what the owner approves is the draft with its hash, which the form sends back; the API
// publishes only a draft that still has it. The button stays disabled until every gate passed and the box is ticked;
// ticking is tied to the hash, so a draft that changed (a refused publish draws the page again with the new one) is a
// box to tick again. Not the owner: the words and no control. What came of the last attempt is in
// the two regions that are always in the page. With nothing to publish (T363) there is no approval at all: the regions
// stay, and what was said takes the focus of the button that left.

const START: PublishState = { status: "idle" };
const publish = orUnavailable<PublishState>(publishAction, () => ({ status: "unavailable" }));

// What a ticked box approves: this draft, read against this live version. A draft that changed, or a restore that moved
// the live version (so the rows to read are others), is something else to approve.
export const approvalOf = (hash: string, liveVersion: number | null) =>
  `${hash}@${liveVersion ?? 0}`;

// Whether the publish button is pressable: the owner, every gate passed, something to publish, and the box ticked for
// what is on the screen now.
export function publishEnabled(state: {
  mayPublish: boolean;
  ready: boolean;
  unchanged: boolean;
  approval: string;
  approved: string | null;
}): boolean {
  const { mayPublish, ready, unchanged, approval, approved } = state;
  return mayPublish && ready && !unchanged && approved === approval;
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
  liveVersion,
  first,
  ready,
  nothing,
  mayPublish,
  playgroundHref,
}: {
  businessId: string;
  hash: string;
  nextVersion: number;
  // The version customers are answered from, or null.
  liveVersion: number | null;
  // Nothing was published yet.
  first: boolean;
  // Every gate passed.
  ready: boolean;
  // Nothing waits to be published (`business/publish-state.ts`).
  nothing: boolean;
  mayPublish: boolean;
  playgroundHref: string;
}) {
  const t = useTranslations("Publish");
  const locale = useLocale();
  const [state, formAction] = useActionState(publish, START);
  // What the owner ticked for: any other draft, or the same one against another live version, is not approved.
  const approval = approvalOf(hash, liveVersion);
  const [approved, setApproved] = useState<string | null>(null);
  const ticked = approved === approval;
  // An answer, whatever it is, uses the approval up: the next publish is read and ticked anew.
  const [answered, setAnswered] = useState(state);
  if (answered !== state) {
    setAnswered(state);
    setApproved(null);
  }
  const button = useRef<HTMLButtonElement>(null);

  // The button is disabled while the action runs, and a disabled button loses focus: give it back, unless the
  // person has gone somewhere else. Not on the mount.
  useEffect(() => {
    if (state.status !== "idle" && document.activeElement === document.body) {
      button.current?.focus({ preventScroll: true });
    }
  }, [state]);

  // "Published" and "unchanged" are about a version: said only while it is the live one, which a restore may have
  // moved since. Compared with what the page was drawn with, so it needs no clearing.
  // A refused publish of a draft that no longer differs from the live version ends the same way: nothing to publish.
  const refused = state.status === "refused";
  const said =
    (state.status === "published" || state.status === "unchanged") && state.version === liveVersion
      ? state
      : refused && nothing && liveVersion !== null
        ? { status: "unchanged" as const, version: liveVersion }
        : null;
  // A refusal is said while what it points at is on the page: the changes, or a condition that did not pass.
  const over = refused && (nothing || (state.refusal.reason === "gates" && ready));

  // The button leaves when nothing is left to publish, and what was said about it takes its focus.
  const message = useRef<HTMLParagraphElement>(null);
  const saidVersion = said?.version ?? null;
  useEffect(() => {
    if (nothing && saidVersion !== null && document.activeElement === document.body) {
      message.current?.focus();
    }
  }, [nothing, saidVersion]);

  // A test chat answers from the live version: before a first publish there is none.
  const tryLink = liveVersion !== null && (
    <a href={playgroundHref} className={cn(buttonVariants({ variant: "secondary" }))}>
      {t("action.try")}
    </a>
  );
  return (
    <section aria-labelledby={nothing ? undefined : "publish-action"}>
      <Card>
        <form action={formAction}>
          <input type="hidden" name="locale" value={locale} />
          <input type="hidden" name="business" value={businessId} />
          <input type="hidden" name="hash" value={hash} />
          {!nothing && (
            <div className="flex flex-col gap-4">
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
                  <Checkbox
                    checked={ticked}
                    disabled={!ready}
                    onChange={(event) => setApproved(event.target.checked ? approval : null)}
                    className="items-start justify-start"
                  >
                    <span className="min-w-0">
                      {t(first ? "action.firstConfirm" : "action.confirm")}
                    </span>
                  </Checkbox>
                  {!ready && (
                    <p id="publish-why" className="text-sm text-muted-foreground">
                      {t("action.blocked")}
                    </p>
                  )}
                  <div className="flex flex-wrap items-center gap-2">
                    <SubmitButton
                      ref={button}
                      label={t("action.submit", { version: nextVersion })}
                      pendingLabel={t("action.pending")}
                      disabled={
                        !publishEnabled({
                          mayPublish,
                          ready,
                          unchanged: nothing,
                          approval,
                          approved,
                        })
                      }
                      describedBy={ready ? undefined : "publish-why"}
                    />
                    {tryLink}
                  </div>
                </>
              )}
            </div>
          )}
          <div
            role="alert"
            className={cn(
              "text-sm text-destructive",
              nothing ? "not-empty:mb-4" : "not-empty:mt-4",
            )}
          >
            {!over && <Result state={state} />}
          </div>
          <p
            role="status"
            ref={message}
            tabIndex={nothing ? -1 : undefined}
            // First in the card when the approval is gone, so its space is under it.
            className={cn(STATUS_CUE, nothing ? "not-empty:mt-0 not-empty:mb-4" : "not-empty:mt-4")}
          >
            {said && <CueIcon />}
            {said?.status === "published" && t("result.done", { version: said.version })}
            {said?.status === "unchanged" && t("result.unchanged", { version: said.version })}
          </p>
          {nothing &&
            (mayPublish ? (
              <div className="flex flex-wrap items-center gap-2">{tryLink}</div>
            ) : (
              <p className="text-sm text-muted-foreground">{t("ownerOnly")}</p>
            ))}
        </form>
      </Card>
    </section>
  );
}
