"use client";

import { useState } from "react";
import { useTranslations } from "next-intl";
import { Badge, Button, Card, ConfirmDialog } from "@aibos/ui";
import type { StaffView } from "../api/diary";
import { setStaffActiveAction } from "../business/diary-actions";
import { draftOf, WEEKDAYS } from "../business/diary-form";
import { useDayName } from "./day-name";
import { ServicesLink, type Treatment } from "./diary-staff-screen";
import { DiaryStatus, useActionForm, useDiaryAction } from "./diary-staff-status";

// The chosen person: the weekly hours, the treatments, and (`children`) the time off. Making someone inactive asks
// first and says how many upcoming appointments stay; nothing is deleted.

function Range({ from, to }: { from: string; to: string }) {
  // Left to right, so the earlier hour is read first.
  return (
    <bdi dir="ltr" className="whitespace-nowrap tabular-nums">
      {from}–{to}
    </bdi>
  );
}

export function StaffPerson({
  businessId,
  timeZone,
  manage,
  person,
  services,
  heading,
  editButton,
  onEdit,
  children,
}: {
  businessId: string;
  timeZone: string;
  manage: boolean;
  person: StaffView;
  services: Treatment[];
  heading: React.Ref<HTMLHeadingElement>;
  editButton: React.Ref<HTMLButtonElement>;
  onEdit: () => void;
  children: React.ReactNode;
}) {
  const t = useTranslations("Diary");
  const dayName = useDayName();
  const actionForm = useActionForm(businessId);
  const [asking, setAsking] = useState(false);
  const [state, run, pending] = useDiaryAction(setStaffActiveAction, () => setAsking(false));
  const setActive = (active: boolean) =>
    run(actionForm({ staff_id: person.id, is_active: String(active) }));
  const days = draftOf(person).days;
  const does = services.filter((service) => person.service_ids.includes(service.id));
  const cell = "py-2.5 pe-3 text-start align-top last:pe-0";

  return (
    <section className="flex flex-col gap-4" data-person>
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div className="flex min-w-0 flex-wrap items-center gap-2">
          <h2 ref={heading} tabIndex={-1} className="min-w-0 text-h2 wrap-anywhere text-foreground">
            <bdi>{person.name}</bdi>
          </h2>
          {!person.is_active && <Badge tone="neutral">{t("inactive")}</Badge>}
        </div>
        {manage && (
          <div className="flex flex-wrap gap-2">
            <Button
              ref={editButton}
              type="button"
              variant="secondary"
              disabled={pending}
              onClick={onEdit}
            >
              {t("person.edit")}
            </Button>
            {/* One button for both, so the focus the dialog gives back is still there after the change. */}
            <Button
              type="button"
              variant="outline"
              loading={pending && !asking}
              disabled={pending}
              onClick={() => (person.is_active ? setAsking(true) : setActive(true))}
            >
              {t(person.is_active ? "person.deactivate" : "person.activate")}
            </Button>
          </div>
        )}
      </div>
      <DiaryStatus state={state} />

      <div className="grid items-start gap-4 lg:grid-cols-2">
        <Card className="flex flex-col gap-3">
          <h3 className="text-h3 text-foreground">{t("hours.title")}</h3>
          <table className="w-full text-sm">
            <thead className="text-small text-muted-foreground">
              <tr className="border-b">
                <th scope="col" className={`${cell} font-medium`}>
                  {t("hours.day")}
                </th>
                <th scope="col" className={`${cell} font-medium`}>
                  {t("hours.hours")}
                </th>
                <th scope="col" className={`${cell} font-medium`}>
                  {t("hours.break")}
                </th>
              </tr>
            </thead>
            <tbody>
              {WEEKDAYS.map((weekday) => {
                const day = days[weekday]!;
                return (
                  <tr key={weekday} className="border-b last:border-b-0" data-weekday={weekday}>
                    <th scope="row" className={`${cell} font-normal`}>
                      {dayName({ weekday })}
                    </th>
                    {day.on ? (
                      <>
                        <td className={cell}>
                          <Range from={day.from} to={day.to} />
                        </td>
                        <td className={cell}>
                          {day.breakFrom !== "" && <Range from={day.breakFrom} to={day.breakTo} />}
                        </td>
                      </>
                    ) : (
                      <td colSpan={2} className={`${cell} text-muted-foreground`}>
                        {t("hours.off")}
                      </td>
                    )}
                  </tr>
                );
              })}
            </tbody>
          </table>
          <p className="text-small text-muted-foreground">
            {t.rich("hours.zone", { zone: () => <bdi dir="ltr">{timeZone}</bdi> })}
          </p>
        </Card>

        <div className="flex min-w-0 flex-col gap-4">
          <Card className="flex flex-col gap-3" data-treatments>
            <h3 className="text-h3 text-foreground">{t("treatments.title")}</h3>
            {does.length === 0 ? (
              <p className="text-sm text-muted-foreground">{t("treatments.none")}</p>
            ) : (
              <ul className="flex flex-col gap-2">
                {does.map((service) => (
                  <li
                    key={service.id}
                    className="flex flex-wrap items-center justify-between gap-x-3 gap-y-1 text-sm"
                  >
                    <span className="min-w-0 wrap-anywhere">
                      <bdi>{service.name}</bdi>
                    </span>
                    {service.duration === null ? (
                      <Badge tone="warning">{t("treatments.noLength")}</Badge>
                    ) : (
                      <span className="text-muted-foreground">
                        {t("treatments.minutes", { count: service.duration })}
                      </span>
                    )}
                  </li>
                ))}
              </ul>
            )}
            {does.some((service) => service.duration === null) && (
              <ServicesLink businessId={businessId} text={t("treatments.fix")} />
            )}
          </Card>
          {children}
        </div>
      </div>

      {manage && (
        <ConfirmDialog
          open={asking}
          onCancel={() => setAsking(false)}
          onConfirm={() => setActive(false)}
          title={t("inactiveDialog.title", { name: person.name })}
          description={t("inactiveDialog.text", { count: person.upcoming_appointments })}
          confirmLabel={t("inactiveDialog.confirm")}
          cancelLabel={t("inactiveDialog.cancel")}
          focusCancel
          loading={pending}
        />
      )}
    </section>
  );
}
