"use client";

import { useId, useState } from "react";
import { useTranslations } from "next-intl";
import { Alert, Button, Card, cn, ConfirmDialog, Radio } from "@aibos/ui";
import type { BackAppointment, BackView } from "../api/diary-switch";
import {
  inGoogle,
  keepKey,
  staysAnyway,
  undecided,
  type Keeps,
  type Progress,
} from "../business/diary-switch";
import { integrationsPath } from "../business/sections";
import { WRAPS } from "./diary-draft-make";
import { useFocusBack } from "./diary-staff-status";
import { useTimeOffText } from "./diary-staff-time-off";
import {
  LinkButton,
  NamedCard,
  NameList,
  NewBadge,
  SwitchNotice,
  WithAside,
  type Notice,
} from "./diary-switch-parts";

// Our own diary back to Google Calendar (T354): first what will be copied, removed and asked about; the copy batch after
// batch; and when it stopped or was left in the middle, what is missing, "try again" and "stay". Without Google there is
// nowhere to copy to: connect it, stop without it after a yes of its own, or stay. To stop is not offered while Google
// is connected and only did not answer (`can_leave`): she would book there blind.

export const keyed = (rows: BackAppointment[]) =>
  rows.map((one) => ({ ...one, key: one.event_id ?? one.appointment_id }));

// `name`: what the bar is of, which is not "copying" once the copy stopped.
function Bar({ copied, total, name }: Progress & { name: string }) {
  const t = useTranslations("Diary.switch.back");
  const text = t("progress", { copied, total });
  return (
    <div className="flex flex-col gap-2">
      <p
        className="text-sm font-medium text-foreground"
        role="status"
        data-progress={`${copied}/${total}`}
      >
        {text}
      </p>
      <div
        role="progressbar"
        aria-label={name}
        aria-valuemin={0}
        aria-valuemax={total}
        aria-valuenow={copied}
        aria-valuetext={text}
        className="h-2 overflow-hidden rounded-full bg-muted"
      >
        <div
          className="h-full rounded-full bg-brand"
          style={{ width: `${total === 0 ? 100 : Math.round((copied / total) * 100)}%` }}
        />
      </div>
    </div>
  );
}

export function CopyRunning({ progress }: { progress: Progress | null }) {
  const t = useTranslations("Diary.switch.back");
  const finishing = progress !== null && progress.copied >= progress.total;
  return (
    <Card className="flex max-w-2xl flex-col gap-4" aria-busy="true" data-copying>
      <h2 tabIndex={-1} className="self-start text-h3 text-foreground" data-said>
        {t("running.title")}
      </h2>
      {progress === null || progress.total === 0 ? (
        <p role="status" className="text-sm">
          {t(progress === null ? "running.starting" : "running.finishing")}
        </p>
      ) : (
        <>
          <Bar {...progress} name={t("running.title")} />
          {finishing && <p className="text-sm">{t("running.finishing")}</p>}
        </>
      )}
      <p className="text-sm text-muted-foreground">{t("running.close")}</p>
    </Card>
  );
}

export function SwitchBack({
  businessId,
  timeZone,
  view,
  failed,
  fresh,
  keeps,
  notice,
  busy,
  onKeep,
  onCopy,
  onStay,
  onLeave,
  onAgain,
}: {
  businessId: string;
  timeZone: string;
  view: BackView;
  // Those Google did not confirm in the run that just stopped. A page opened anew knows only how many are missing.
  failed: BackAppointment[];
  // The removals and questions that the owner was not shown before the last press.
  fresh: string[];
  keeps: Keeps;
  notice: Notice | null;
  busy: "stay" | "leave" | "again" | null;
  onKeep: (keeps: Keeps) => void;
  onCopy: () => void;
  onStay: () => void;
  onLeave: () => void;
  onAgain: () => void;
}) {
  const t = useTranslations("Diary.switch.back");
  const common = useTranslations("Diary.switch");
  const times = useTimeOffText(timeZone);
  const press = useFocusBack(busy !== null);
  const id = useId();
  const [asking, setAsking] = useState(false);
  // An answer closes the question; what it came to is said on the page.
  const [was, setWas] = useState(busy);
  if (was !== busy) {
    setWas(busy);
    if (was === "leave") setAsking(false);
  }

  const paused = view.paused_at !== null;
  const read = view.google === "read";
  const series = view.conflicts.filter(staysAnyway);
  const conflicts = view.conflicts.filter((one) => !staysAnyway(one));
  const open = undecided(conflicts, keeps).length;
  const standing = inGoogle(view, keeps);
  const missing = standing.total - standing.copied;

  const stay = paused ? (
    <Button
      type="button"
      variant="secondary"
      className={WRAPS}
      disabled={busy !== null}
      loading={busy === "stay"}
      onClick={(event) => {
        press(event.currentTarget);
        onStay();
      }}
    >
      {t("stay")}
    </Button>
  ) : (
    <LinkButton path={integrationsPath(businessId)}>{t("stay")}</LinkButton>
  );
  const said = (
    <div role="alert" className="empty:-mt-4">
      {notice !== null && <SwitchNotice businessId={businessId} notice={notice} />}
    </div>
  );
  // With no Google there is nowhere to book after going back.
  const points = [
    t(view.google === "none" ? "none.after" : "after.one"),
    ...(["alone", "kept", "safe"] as const).map((one) => t(`after.${one}`)),
  ];

  if (!read) {
    const words = view.google === "none" ? "none" : "unreadable";
    return (
      <WithAside
        title={t("afterTitle")}
        points={points}
        action={
          <>
            {said}
            <Card className="flex flex-col gap-4" data-google={view.google}>
              <Alert tone="warning" title={t(`${words}.title`)}>
                <p>
                  {view.google === "none"
                    ? t("none.text", { count: missing })
                    : t("unreadable.text")}
                </p>
                {view.google === "unreadable" && !view.can_leave && (
                  <p>{t("unreadable.connected")}</p>
                )}
              </Alert>
              {paused && <p className="text-sm">{t("stopped.messages")}</p>}
              <div className="flex flex-col gap-2 sm:flex-row sm:flex-wrap">
                {view.google === "unreadable" && (
                  <Button
                    type="button"
                    className={WRAPS}
                    disabled={busy !== null}
                    loading={busy === "again"}
                    onClick={(event) => {
                      press(event.currentTarget);
                      onAgain();
                    }}
                  >
                    {common("again")}
                  </Button>
                )}
                <LinkButton
                  path={integrationsPath(businessId)}
                  variant={view.google === "none" ? "primary" : "secondary"}
                >
                  {t(view.google === "none" ? "connect" : "reconnect")}
                </LinkButton>
                {view.can_leave && (
                  <Button
                    type="button"
                    variant="secondary"
                    className={WRAPS}
                    disabled={busy !== null}
                    onClick={() => setAsking(true)}
                  >
                    {t("leave")}
                  </Button>
                )}
                {stay}
              </div>
              {view.can_leave && <p className="text-sm text-muted-foreground">{t("leaveNote")}</p>}
              {paused && <p className="text-sm text-muted-foreground">{t("stopped.stayNote")}</p>}
            </Card>
            <ConfirmDialog
              open={asking && view.can_leave}
              onCancel={() => setAsking(false)}
              onConfirm={onLeave}
              title={t("leaveDialog.title")}
              description={
                <>
                  {view.total === 0 && <>{t("leaveDialog.none")} </>}
                  {missing > 0 && <>{t("leaveDialog.copied", { count: missing })} </>}
                  {standing.copied > 0 && (
                    <>{t("leaveDialog.already", { count: standing.copied })} </>
                  )}
                  {t("leaveDialog.messages")} {t("leaveDialog.old")} {t("leaveDialog.later")}
                </>
              }
              confirmLabel={t("leaveDialog.confirm")}
              cancelLabel={t("leaveDialog.cancel")}
              tone="destructive"
              loading={busy === "leave"}
            />
          </>
        }
      />
    );
  }

  const choice = (one: BackAppointment) => {
    const key = keepKey(one);
    const ours = !one.booked ? "oursRemove" : one.google_series ? "oursBeside" : "oursMove";
    const there =
      one.google_starts_at && one.google_ends_at
        ? times({ starts_at: one.google_starts_at, ends_at: one.google_ends_at })
        : "";
    return (
      <li key={key} className="border-t py-3 text-sm" data-conflict>
        <fieldset className="flex flex-col gap-1.5">
          <legend className="flex flex-wrap gap-x-3">
            <bdi className="font-medium">{one.customer_name}</bdi>
            <NewBadge kind={fresh.includes(key) ? "fresh" : null} />
            <span className="text-muted-foreground">
              <bdi>{one.service_name}</bdi> {common("with", { person: one.person })}
            </span>
          </legend>
          <p>
            {one.booked ? t("conflicts.here", { when: times(one) }) : t("conflicts.hereCancelled")}
          </p>
          <p>
            {t(one.google_series ? "conflicts.thereSeries" : "conflicts.there", { when: there })}
          </p>
          <div className="mt-1 flex flex-wrap gap-x-6 gap-y-2">
            {(["google", "ours"] as const).map((keep) => (
              <Radio
                key={keep}
                name={`${id}-${key}`}
                checked={keeps[key] === keep}
                disabled={busy !== null}
                onChange={() => onKeep({ ...keeps, [key]: keep })}
              >
                <span className="flex flex-col">
                  <span className="font-medium">{t(`conflicts.${keep}`)}</span>
                  <span className="text-small text-muted-foreground">
                    {t(`conflicts.${keep === "google" ? "googleKeep" : ours}`)}
                  </span>
                </span>
              </Radio>
            ))}
          </div>
        </fieldset>
      </li>
    );
  };

  const lists = (
    <>
      {fresh.length > 0 && (
        <Card
          className="flex flex-col gap-1 border-warning/50 bg-warning-soft text-sm"
          data-unseen={fresh.length}
        >
          <h2 tabIndex={-1} className="self-start font-semibold text-warning" data-said>
            {t("unseenTitle")}
          </h2>
          <p>{t("unseenText", { count: fresh.length })}</p>
        </Card>
      )}
      {conflicts.length > 0 && (
        <Card className="flex flex-col gap-3 border-warning/50" data-group="conflicts">
          <h2 className="text-h3 text-foreground">
            {t("conflicts.title", { count: conflicts.length })}
          </h2>
          <p className="text-sm text-muted-foreground">{t("conflicts.text")}</p>
          <ul>{conflicts.map(choice)}</ul>
        </Card>
      )}
      {(
        [
          ["removals", view.removals],
          ["series", series],
        ] as const
      ).map(([group, rows]) =>
        rows.length === 0 ? null : (
          <NamedCard
            key={group}
            name={group}
            title={t(`${group}.title`, { count: rows.length })}
            text={t(`${group}.text`)}
          >
            <NameList
              rows={keyed(rows).map((one) => ({
                ...one,
                mark:
                  fresh.includes(one.key) || fresh.includes(keepKey(one))
                    ? ("fresh" as const)
                    : null,
              }))}
              timeZone={timeZone}
            />
          </NamedCard>
        ),
      )}
    </>
  );
  const undecidedLine = (space: string) => (
    <p
      id={`${id}-left`}
      role="status"
      className={cn("text-sm text-muted-foreground", space)}
      data-left={open > 0 ? "some" : "none"}
    >
      {open > 0 ? t("undecided", { count: open }) : null}
    </p>
  );
  // What is still to happen in Google beside the copies, where there is any of it.
  const rest = (
    [
      ["toMove", view.to_move],
      [
        "waiting",
        conflicts.filter((one) => one.booked && undecided([one], keeps).length > 0).length,
      ],
      ["toRemove", view.removals.length],
    ] as const
  ).filter(([, count]) => count > 0);
  const restLines = rest.map(([name, count]) => <li key={name}>{t(name, { count })}</li>);
  const LINES = "flex list-disc flex-col gap-1 ps-5 text-sm";
  const timeOff = view.time_off > 0 && (
    <Alert tone="warning" data-time-off={view.time_off}>
      <p>{t("timeOff", { count: view.time_off })}</p>
    </Alert>
  );
  const copy = (label: string) => (
    <Button
      type="button"
      className={WRAPS}
      disabled={busy !== null || open > 0}
      aria-describedby={`${id}-left`}
      onClick={onCopy}
    >
      {label}
    </Button>
  );

  if (paused) {
    return (
      <WithAside
        title={t("afterTitle")}
        points={points}
        action={
          <>
            {said}
            <Card className="flex flex-col gap-4" data-stopped>
              <h2 tabIndex={-1} className="self-start text-h3 text-foreground" data-said>
                {t("stopped.title")}
              </h2>
              {view.total > 0 && <Bar {...standing} name={t("stopped.title")} />}
              {failed.length > 0 ? (
                <Alert
                  tone="warning"
                  title={t("stopped.failed", { count: failed.length })}
                  data-failed
                >
                  <div className="flex flex-col gap-2">
                    <NameList rows={keyed(failed)} timeZone={timeZone} />
                    <p>{t("stopped.failedText", { count: failed.length })}</p>
                  </div>
                </Alert>
              ) : (
                <>
                  {view.to_add > 0 && (
                    <p className="text-sm">{t("stopped.missing", { count: view.to_add })}</p>
                  )}
                  {rest.length > 0 && <ul className={LINES}>{restLines}</ul>}
                </>
              )}
              {timeOff}
              <p className="text-sm text-muted-foreground">{t("stopped.messages")}</p>
              <div className="flex flex-col gap-2 sm:flex-row sm:flex-wrap">
                {copy(t(failed.length > 0 ? "stopped.again" : "stopped.goOn"))}
                {stay}
              </div>
              {undecidedLine("empty:-mt-4")}
              <p className="text-sm text-muted-foreground">{t("stopped.stayNote")}</p>
            </Card>
          </>
        }
      >
        {lists}
      </WithAside>
    );
  }
  return (
    <WithAside
      title={t("afterTitle")}
      points={points}
      action={
        <>
          {said}
          <Card className="flex flex-col gap-3" data-plan>
            <h2 className="text-h3 text-foreground">{t("title", { count: view.total })}</h2>
            {(view.total > 0 || rest.length > 0) && (
              <ul className={LINES}>
                {view.to_add > 0 && <li>{t("toAdd", { count: view.to_add })}</li>}
                {view.copied > 0 && <li>{t("there", { count: view.copied })}</li>}
                {restLines}
              </ul>
            )}
            {view.to_add > 0 && <p className="text-sm">{t("carries")}</p>}
            {timeOff}
            <p className="text-sm text-muted-foreground">{t("pause")}</p>
            <div className="flex flex-wrap gap-2">
              {copy(t(view.total > 0 ? "press" : "pressEmpty"))}
              {stay}
            </div>
            {undecidedLine("empty:-mt-3")}
          </Card>
        </>
      }
    >
      {lists}
    </WithAside>
  );
}
