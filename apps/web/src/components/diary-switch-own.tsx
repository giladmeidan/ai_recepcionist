"use client";

import { useId } from "react";
import { useFormatter, useTranslations } from "next-intl";
import { Alert, Button, Card, FieldError, Select } from "@aibos/ui";
import {
  EVERYONE,
  leftToChoose,
  NOBODY,
  type Choices,
  type Difference,
  type Person,
  type Seen,
  type SwitchRow,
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
  useStart,
  WithAside,
  type Mark,
  type Notice,
} from "./diary-switch-parts";

// Google Calendar to our own diary (T354): every appointment the receptionist booked gets a person, every other event
// says whose time it takes, and what will not move is named. Nothing is written before the press, and the press is off
// until every appointment has a person. The API checks it all again and reads Google once more.

const ROW_REASONS = ["person_missing", "person_not_active", "event_too_long", "same_hour"] as const;

const markOf = (difference: Difference | null, id: string): Mark =>
  difference?.fresh.includes(id) ? "fresh" : difference?.changed.includes(id) ? "moved" : null;

export function SwitchToOwn({
  businessId,
  timeZone,
  seen,
  people,
  choices,
  difference,
  notice,
  busy,
  onChoose,
  onPress,
  onAgain,
}: {
  businessId: string;
  timeZone: string;
  seen: Seen;
  people: Person[];
  choices: Choices;
  // Given after a press that changed nothing because the list had changed.
  difference: Difference | null;
  notice: Notice | null;
  busy: "press" | "again" | null;
  onChoose: (choices: Choices) => void;
  onPress: () => void;
  onAgain: () => void;
}) {
  const t = useTranslations("Diary.switch.own");
  const common = useTranslations("Diary.switch");
  const format = useFormatter();
  const start = useStart(timeZone);
  const times = useTimeOffText(timeZone);
  const press = useFocusBack(busy !== null);
  const id = useId();

  const left = leftToChoose(seen, choices);
  const ready = left.people === 0 && left.tooLong === 0;
  const found = seen.appointments.length + seen.events.length;
  const nothing =
    found === 0 &&
    [seen.cancelled_here, seen.removed, seen.gone, seen.not_read].every((one) => one.length === 0);
  const date = (iso: string) =>
    format.dateTime(new Date(iso), { day: "numeric", month: "long", year: "numeric", timeZone });

  const refused =
    notice?.kind === "problem" && notice.problem.status === "refused" ? notice.problem : null;
  const rowError = (row: SwitchRow) => {
    if (row.too_long) return t("row.event_too_long");
    const reason = ROW_REASONS.find((one) => one === refused?.reason);
    return reason !== undefined && refused?.ids.includes(row.id) ? t(`row.${reason}`) : null;
  };

  const box = (row: {
    key: string;
    name: string;
    group: string;
    when: string;
    who: React.ReactNode;
    what: React.ReactNode;
    select: React.ReactNode;
    error?: string | null;
  }) => (
    <li
      key={row.key}
      className="grid gap-x-4 gap-y-2 border-t py-3 text-sm sm:grid-cols-[9.5rem_minmax(0,1fr)_13rem] sm:items-center"
      data-row={row.group}
    >
      <span className="tabular-nums">{row.when}</span>
      <span className="flex min-w-0 flex-col">
        <span className="flex flex-wrap items-center gap-2">
          <bdi className="min-w-0 font-medium break-words">{row.who}</bdi>
          <NewBadge kind={markOf(difference, row.key)} />
        </span>
        <span className="text-small text-muted-foreground">{row.what}</span>
      </span>
      <div>
        {row.select}
        <FieldError id={`${id}-${row.key}`}>{row.error}</FieldError>
      </div>
    </li>
  );

  const minutes = (row: SwitchRow) =>
    Math.round((Date.parse(row.ends_at) - Date.parse(row.starts_at)) / 60_000);
  const what = (row: SwitchRow) => (
    <>
      <bdi>{row.service_name}</bdi>
      {row.too_long ? null : <>, {common("minutes", { count: minutes(row) })}</>}
    </>
  );
  const named = (rows: SwitchRow[]) => (
    <NameList
      rows={rows.map((one) => ({ ...one, key: one.id, mark: markOf(difference, one.id) }))}
      timeZone={timeZone}
    />
  );

  const action = (
    <>
      <div role="alert" className="empty:-mt-4">
        {notice !== null && (
          <SwitchNotice
            businessId={businessId}
            notice={notice}
            googleRead={seen.google_read}
            listed={[...seen.appointments, ...seen.cancelled_here].map((one) => one.id)}
          />
        )}
      </div>
      <div className="flex flex-col gap-2">
        <div className="flex flex-wrap items-center gap-2">
          <Button
            type="button"
            className={WRAPS}
            disabled={!ready || busy !== null}
            loading={busy === "press"}
            aria-describedby={`${id}-left`}
            onClick={(event) => {
              press(event.currentTarget);
              onPress();
            }}
          >
            {t("press")}
          </Button>
          {(left.tooLong > 0 || notice !== null) && (
            <Button
              type="button"
              variant="secondary"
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
          {busy !== "press" && (
            <LinkButton path={integrationsPath(businessId)}>{common("notYet")}</LinkButton>
          )}
        </div>
        <div
          id={`${id}-left`}
          role="status"
          className="text-sm text-muted-foreground"
          data-left={ready ? "none" : "some"}
        >
          {busy === "press" ? (
            <p>{t("pressing")}</p>
          ) : (
            <>
              {left.tooLong > 0 && <p>{t("tooLong", { count: left.tooLong })}</p>}
              {left.people > 0 && <p>{t("missing", { count: left.people })}</p>}
              {ready && !nothing && seen.appointments.length > 0 && <p>{t("ready")}</p>}
            </>
          )}
        </div>
      </div>
    </>
  );

  return (
    <WithAside
      title={t("afterTitle")}
      points={(["own", "safe", "notInGoogle", "notBlocking", "desk"] as const).map((one) =>
        t(`after.${one}`),
      )}
      action={action}
    >
      {!seen.google_read && (
        <Alert
          tone="warning"
          title={t("noGoogleTitle")}
          actions={<LinkButton path={integrationsPath(businessId)}>{t("connect")}</LinkButton>}
          data-no-google
        >
          <p>{t("noGoogleText")}</p>
        </Alert>
      )}
      {seen.google_read && nothing && (
        <Card data-nothing>
          <p className="text-sm">{t("empty")}</p>
        </Card>
      )}

      {seen.cancelled_here.length > 0 && (
        <Card className="flex flex-col gap-3 border-warning/50" data-group="cancelled_here">
          <h2 className="text-h3 text-foreground">
            {t("cancelled.title", { count: seen.cancelled_here.length })}
          </h2>
          <p className="text-sm text-muted-foreground">{t("cancelled.text")}</p>
          <ul>
            {seen.cancelled_here.map((row) =>
              box({
                key: row.id,
                name: row.customer_name,
                group: "cancelled_here",
                when: row.too_long ? times(row) : start(row.starts_at),
                who: row.customer_name,
                what: what(row),
                select: (
                  <Select
                    value={choices.back[row.id] ?? ""}
                    disabled={busy !== null || row.too_long}
                    aria-invalid={rowError(row) !== null || undefined}
                    aria-label={t("cancelled.label", {
                      customer: row.customer_name,
                      when: start(row.starts_at),
                    })}
                    aria-describedby={`${id}-${row.id}`}
                    onChange={(event) =>
                      onChoose({
                        ...choices,
                        back: { ...choices.back, [row.id]: event.target.value },
                      })
                    }
                  >
                    <option value="">{t("cancelled.stays")}</option>
                    {people.map((one) => (
                      <option key={one.id} value={one.id}>
                        {t("cancelled.back", { person: one.name })}
                      </option>
                    ))}
                  </Select>
                ),
                error: row.too_long ? t("cancelled.tooLong") : rowError(row),
              }),
            )}
          </ul>
        </Card>
      )}

      {seen.appointments.length > 0 && (
        <NamedCard
          name="appointments"
          title={t("appointments.title", { count: seen.appointments.length })}
          text={t("appointments.text")}
        >
          <ul>
            {seen.appointments.map((row) =>
              box({
                key: row.id,
                name: row.customer_name,
                group: "appointments",
                when: row.too_long ? times(row) : start(row.starts_at),
                who: row.customer_name,
                what: what(row),
                select: (
                  <Select
                    value={choices.people[row.id] ?? ""}
                    disabled={busy !== null || row.too_long}
                    aria-invalid={!choices.people[row.id] || rowError(row) !== null || undefined}
                    className={choices.people[row.id] ? undefined : "text-destructive"}
                    aria-label={t("appointments.label", {
                      customer: row.customer_name,
                      when: start(row.starts_at),
                    })}
                    aria-describedby={`${id}-${row.id}`}
                    onChange={(event) =>
                      onChoose({
                        ...choices,
                        people: { ...choices.people, [row.id]: event.target.value },
                      })
                    }
                  >
                    <option value="" disabled>
                      {t("appointments.choose")}
                    </option>
                    {people.map((one) => (
                      <option key={one.id} value={one.id}>
                        {one.name}
                      </option>
                    ))}
                  </Select>
                ),
                error: rowError(row),
              }),
            )}
          </ul>
        </NamedCard>
      )}

      {seen.events.length > 0 && (
        <NamedCard
          name="events"
          title={t("events.title", { count: seen.events.length })}
          text={t("events.text")}
        >
          <ul>
            {seen.events.map((event) => {
              const title = event.title === "" ? t("events.untitled") : event.title;
              const when = times(event);
              return box({
                key: event.key,
                name: title,
                group: "events",
                when: event.times > 1 ? t("events.next", { when }) : when,
                who: title,
                what:
                  event.times > 1
                    ? t("events.series", { count: event.times, until: date(seen.until) })
                    : null,
                select: (
                  <Select
                    value={choices.events[event.key] ?? EVERYONE}
                    disabled={busy !== null}
                    aria-label={t("events.label", { event: title, when })}
                    onChange={(change) =>
                      onChoose({
                        ...choices,
                        events: { ...choices.events, [event.key]: change.target.value },
                      })
                    }
                  >
                    <option value={EVERYONE}>{t("events.everyone")}</option>
                    {people.length > 1 &&
                      people.map((one) => (
                        <option key={one.id} value={one.id}>
                          {t("events.person", { person: one.name })}
                        </option>
                      ))}
                    <option value={NOBODY}>{t("events.nobody")}</option>
                  </Select>
                ),
              });
            })}
          </ul>
        </NamedCard>
      )}

      {(["removed", "gone", "not_read"] as const).map((group) => {
        const words = group === "not_read" ? "notRead" : group;
        return seen[group].length === 0 ? null : (
          <NamedCard
            key={group}
            name={group}
            title={t(`${words}.title`, { count: seen[group].length })}
            text={t(`${words}.text`)}
          >
            {named(seen[group])}
          </NamedCard>
        );
      })}

      <div className="flex flex-col gap-1 text-small text-muted-foreground" data-read>
        {seen.already_here > 0 && <p>{t("alreadyHere", { count: seen.already_here })}</p>}
        {seen.blocks_kept > 0 && <p>{t("blocksKept", { count: seen.blocks_kept })}</p>}
        {seen.google_read && <p>{t("until", { date: date(seen.until) })}</p>}
      </div>
    </WithAside>
  );
}
