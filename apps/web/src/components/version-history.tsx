"use client";

import { useActionState, useEffect, useRef, useState, startTransition } from "react";
import { useFormatter, useLocale, useTranslations } from "next-intl";
import { Button, Card, ConfirmDialog } from "@aibos/ui";
import type { HistoryEntry } from "../api/snapshots";
import { orUnavailable } from "../business/or-unavailable";
import { rollbackAction, type RollbackState } from "../business/rollback-action";
import { ScrollBox } from "./facts-table";
import { StatusPill } from "./status-pill";

// The versions ever published, newest first (T307), each with who published it ("you" or "another member": never a
// name or an email) and, for the owner, a restore. A restore asks first, in a dialog that cannot be dismissed while
// it runs; it moves the pointer only (nothing is copied), so open conversations keep their version.

const START: RollbackState = { status: "idle" };
const restore = orUnavailable<RollbackState>(rollbackAction, () => ({ status: "unavailable" }));

export function VersionHistory({
  businessId,
  history,
  truncated,
  mayRestore,
  timeZone,
}: {
  businessId: string;
  history: HistoryEntry[];
  truncated: boolean;
  mayRestore: boolean;
  timeZone: string;
}) {
  const t = useTranslations("Publish.history");
  const publish = useTranslations("Publish");
  const locale = useLocale();
  const format = useFormatter();
  const [state, action, pending] = useActionState(restore, START);
  const [target, setTarget] = useState<number | null>(null);

  // An answer closes the dialog and the result is said under the table; the focus goes back to the button that
  // opened it (the dialog does this, and the button may be gone when it was the one restored).
  const [answered, setAnswered] = useState(state);
  if (answered !== state) {
    setAnswered(state);
    if (state.status !== "idle") setTarget(null);
  }
  const message = useRef<HTMLParagraphElement>(null);
  useEffect(() => {
    if (state.status !== "idle") message.current?.focus();
  }, [state]);

  function confirm() {
    if (target === null) return;
    const data = new FormData();
    data.set("locale", locale);
    data.set("business", businessId);
    data.set("version", String(target));
    startTransition(() => action(data));
  }

  // "Restored" and "already" are about a version: said only while it is the live one, which a later publish moves.
  const live = history.find((entry) => entry.is_live)?.version;
  const said =
    state.status === "restored" || state.status === "already"
      ? state.version === live
        ? t(state.status, { version: state.version })
        : null
      : state.status === "idle"
        ? null
        : t(state.status);
  const bad = state.status !== "idle" && state.status !== "restored" && state.status !== "already";

  const status = (entry: HistoryEntry) =>
    entry.is_live ? (
      <StatusPill tone="approved">{t("liveNow")}</StatusPill>
    ) : (
      <span className="text-muted-foreground">{t("replaced")}</span>
    );
  const when = (entry: HistoryEntry) =>
    format.dateTime(new Date(entry.published_at), {
      dateStyle: "medium",
      timeStyle: "short",
      timeZone,
    });
  const restoreButton = (entry: HistoryEntry, className?: string) =>
    mayRestore && !entry.is_live ? (
      <Button
        type="button"
        variant="secondary"
        className={className}
        aria-label={t("restoreOf", { version: entry.version })}
        onClick={() => setTarget(entry.version)}
      >
        {t("restore")}
      </Button>
    ) : null;

  return (
    <section aria-labelledby="publish-history">
      <Card className="p-0">
        <div className="px-5 pt-4.5 pb-3.5">
          <h2 id="publish-history" className="text-h3">
            {t("title")}
          </h2>
          <p className="text-small text-muted-foreground">{t("hint")}</p>
        </div>
        <p
          ref={message}
          role={bad ? "alert" : "status"}
          tabIndex={-1}
          className={
            said === null
              ? undefined
              : `mx-5 mb-3 text-sm ${bad ? "font-medium text-destructive" : ""}`
          }
        >
          {said}
        </p>
        {history.length === 0 ? (
          <p className="border-t px-5 py-4 text-sm">{t("empty")}</p>
        ) : (
          <>
            {/* A phone: one card a version, the restore as wide as the card. */}
            <ul className="border-t sm:hidden">
              {history.map((entry) => (
                <li
                  key={entry.version}
                  data-version={entry.version}
                  className="flex flex-col gap-2 border-t px-5 py-3 first:border-t-0"
                >
                  <div className="flex items-center justify-between gap-2">
                    <span className="font-medium">
                      {publish("liveVersion", { version: entry.version })}
                    </span>
                    {status(entry)}
                  </div>
                  <p className="text-sm text-muted-foreground">
                    {when(entry)}
                    {" · "}
                    <span className="sr-only">{t("byLabel")}: </span>
                    {entry.published_by_you ? t("you") : t("other")}
                  </p>
                  {restoreButton(entry, "w-full")}
                </li>
              ))}
            </ul>
            <div className="hidden sm:block">
              <ScrollBox labelledBy="publish-history">
                <table className="w-full min-w-136 text-sm">
                  <thead>
                    <tr className="text-small text-muted-foreground">
                      <th scope="col" className="px-5 py-2 text-start font-medium">
                        {t("version")}
                      </th>
                      <th scope="col" className="px-3 py-2 text-start font-medium">
                        {t("status")}
                      </th>
                      <th scope="col" className="px-3 py-2 text-start font-medium">
                        {t("date")}
                      </th>
                      <th scope="col" className="px-3 py-2 text-start font-medium">
                        {t("by")}
                      </th>
                      <th scope="col" className="px-5 py-2 text-start font-medium">
                        <span className="sr-only">{t("restore")}</span>
                      </th>
                    </tr>
                  </thead>
                  <tbody>
                    {history.map((entry) => (
                      <tr
                        key={entry.version}
                        data-version={entry.version}
                        className="border-t align-middle"
                      >
                        <th scope="row" className="px-5 py-3 text-start font-medium">
                          {publish("liveVersion", { version: entry.version })}
                        </th>
                        <td className="px-3 py-3">{status(entry)}</td>
                        <td className="px-3 py-3">{when(entry)}</td>
                        <td className="px-3 py-3">
                          {entry.published_by_you ? t("you") : t("other")}
                        </td>
                        <td className="px-5 py-3 text-end">{restoreButton(entry)}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </ScrollBox>
            </div>
          </>
        )}
        {truncated && (
          <p className="border-t px-5 py-3 text-small text-muted-foreground">{t("truncated")}</p>
        )}
      </Card>
      {mayRestore && (
        <ConfirmDialog
          open={target !== null}
          loading={pending}
          focusCancel
          onCancel={() => setTarget(null)}
          onConfirm={confirm}
          title={t("dialogTitle", { version: target ?? 0 })}
          description={t("dialogText", { version: target ?? 0 })}
          confirmLabel={t("confirm", { version: target ?? 0 })}
          cancelLabel={t("cancel")}
        />
      )}
    </section>
  );
}
