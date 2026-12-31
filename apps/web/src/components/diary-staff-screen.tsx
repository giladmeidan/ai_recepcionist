"use client";

import { useEffect, useRef, useState } from "react";
import { useLocale, useTranslations } from "next-intl";
import { Alert, Badge, Button, buttonVariants, cn, EmptyState, PageHeader } from "@aibos/ui";
import type { StaffView, TimeOffView } from "../api/diary";
import { detailsPath, diaryDraftPath } from "../business/sections";
import { getPathname } from "../i18n/navigation";
import { WRAPS } from "./diary-draft-make";
import { StaffForm } from "./diary-staff-form";
import { StaffPerson } from "./diary-staff-person";
import { DiaryStatus, IDLE } from "./diary-staff-status";
import { TimeOff } from "./diary-staff-time-off";
import { TeamIcon } from "./team-icon";

// "צוות" (T348, the booking diary's first screen): who works, a picker of the people, the chosen one's hours,
// treatments and time off, and the one form that adds or edits a person. The owner and an administrator have the
// controls; an operator and a viewer read it.

export type Treatment = { id: string; name: string; duration: number | null };

const LINK = "font-medium text-brand underline-offset-2 hover:text-brand-hover hover:underline";

// The services section of the Brain, where a treatment is added or given a length.
export function ServicesLink({ businessId, text }: { businessId: string; text: string }) {
  const locale = useLocale();
  return (
    <a
      href={getPathname({ href: detailsPath(businessId, "services"), locale })}
      className={cn("inline-flex min-h-11 items-center text-small md:min-h-0", LINK)}
    >
      {text}
    </a>
  );
}

export function DiaryStaffScreen({
  businessId,
  timeZone,
  manage,
  staff,
  services,
  timeOff,
  today,
  fill = null,
}: {
  businessId: string;
  timeZone: string;
  // The owner or an administrator: the controls.
  manage: boolean;
  staff: StaffView[];
  services: Treatment[];
  timeOff: TimeOffView[];
  // The business's local date, YYYY-MM-DD.
  today: string;
  // The link to the draft that fills this in from the Brain (T351): a new draft, the open one, or no link.
  fill?: "start" | "open" | null;
}) {
  const t = useTranslations("Diary");
  const locale = useLocale();
  const [chosen, setChosen] = useState<string | null>(staff[0]?.id ?? null);
  // The form: a new person, the chosen one, or closed.
  const [editing, setEditing] = useState<"new" | "edit" | null>(null);
  const [saved, setSaved] = useState(false);
  const person = staff.find((one) => one.id === chosen) ?? staff[0] ?? null;

  // Where the focus goes once the form is gone: back to the button that opened it, or to the person just saved.
  const add = useRef<HTMLButtonElement>(null);
  const edit = useRef<HTMLButtonElement>(null);
  const heading = useRef<HTMLHeadingElement>(null);
  const focus = useRef<React.RefObject<HTMLElement | null> | null>(null);
  useEffect(() => {
    if (editing !== null || focus.current === null) return;
    focus.current.current?.focus();
    focus.current = null;
  }, [editing]);

  const open = (which: "new" | "edit") => {
    setSaved(false);
    setEditing(which);
  };

  const addButton = manage && editing === null && (
    <Button ref={add} type="button" onClick={() => open("new")}>
      {t("add")}
    </Button>
  );

  const fillLink = manage && fill !== null && editing === null && (
    <a
      href={getPathname({ href: diaryDraftPath(businessId), locale })}
      className={cn(buttonVariants({ variant: "secondary" }), WRAPS)}
      data-fill={fill}
    >
      {t(fill === "open" ? "mode.toDraft" : "fill")}
    </a>
  );

  return (
    <main className="flex flex-col gap-6">
      <PageHeader
        title={t("title")}
        description={t("lead")}
        actions={
          staff.length > 0 ? (
            <>
              {addButton}
              {fillLink}
            </>
          ) : undefined
        }
      />
      {!manage && (
        <p className="text-small text-muted-foreground" data-read-only>
          {t("readOnly")}
        </p>
      )}
      {services.length === 0 && (
        <Alert tone="info">
          <p>{t("noServices")}</p>
          <ServicesLink businessId={businessId} text={t("toServices")} />
        </Alert>
      )}
      <DiaryStatus state={saved ? { status: "saved", staffId: "" } : IDLE} />

      {editing !== null ? (
        <StaffForm
          businessId={businessId}
          person={editing === "edit" ? person : null}
          services={services}
          onCancel={() => {
            focus.current = editing === "new" ? add : edit;
            setEditing(null);
          }}
          onSaved={(staffId) => {
            focus.current = heading;
            setChosen(staffId);
            setSaved(true);
            setEditing(null);
          }}
        />
      ) : person === null ? (
        <EmptyState
          icon={<TeamIcon />}
          title={t("emptyTitle")}
          description={t("emptyText")}
          action={
            manage ? (
              <>
                {addButton}
                {fillLink}
              </>
            ) : undefined
          }
        />
      ) : (
        <>
          <div role="group" aria-label={t("pickerLabel")} className="flex flex-wrap gap-2">
            {staff.map((one) => {
              const names = services.filter((s) => one.service_ids.includes(s.id));
              const current = one.id === person.id;
              return (
                <button
                  key={one.id}
                  type="button"
                  aria-pressed={current}
                  onClick={() => {
                    setSaved(false);
                    setChosen(one.id);
                  }}
                  className={cn(
                    "flex min-h-11 max-w-full min-w-40 flex-col items-start gap-0.5 rounded-xl border bg-card px-4 py-2.5 text-start sm:max-w-64",
                    current ? "border-primary" : "hover:bg-secondary",
                  )}
                >
                  <span className="flex max-w-full items-center gap-2 text-sm font-semibold text-foreground">
                    <span className="truncate">
                      <bdi>{one.name}</bdi>
                    </span>
                    {!one.is_active && <Badge tone="neutral">{t("inactive")}</Badge>}
                  </span>
                  <span className="max-w-full truncate text-caption text-muted-foreground">
                    {names.length === 0 ? (
                      t("pickerNoTreatments")
                    ) : (
                      <bdi>{names.map((s) => s.name).join(", ")}</bdi>
                    )}
                  </span>
                </button>
              );
            })}
          </div>
          <StaffPerson
            key={person.id}
            businessId={businessId}
            timeZone={timeZone}
            manage={manage}
            person={person}
            services={services}
            heading={heading}
            editButton={edit}
            onEdit={() => open("edit")}
          >
            <TimeOff
              businessId={businessId}
              timeZone={timeZone}
              today={today}
              manage={manage}
              person={person}
              entries={timeOff.filter((one) => one.staff_id === null || one.staff_id === person.id)}
              staff={staff}
            />
          </StaffPerson>
        </>
      )}
    </main>
  );
}
