"use client";

import { useTranslations } from "next-intl";
import { Checkbox, cn, FieldError, Input, Label } from "@aibos/ui";
import { WEEKDAYS, type DayDraft, type Problems } from "../business/diary-form";
import { useDayName } from "./day-name";

// The seven days of a week as they are typed: a tick per day, then its hours and break. Used by the person's form
// (T348) and by the draft's hours (T351). `id` keeps the ids of two of these on one page apart.
export function WeekFields({
  id,
  days,
  problems,
  onDay,
}: {
  id: string;
  days: DayDraft[];
  problems: Problems;
  onDay: (weekday: number, change: Partial<DayDraft>) => void;
}) {
  const t = useTranslations("Diary.form");
  const dayName = useDayName();

  const problem = (key: string) => {
    const found = problems[key];
    return (
      <FieldError id={`${id}-${key}`} role="alert">
        {found ? t(`problems.${found}`) : null}
      </FieldError>
    );
  };
  const about = (key: string) =>
    problems[key] ? { "aria-invalid": true, "aria-describedby": `${id}-${key}` } : {};

  const time = (
    weekday: number,
    name: string,
    field: keyof Omit<DayDraft, "on">,
    label: string,
  ) => (
    <div className="flex min-w-0 flex-col gap-1.5">
      <Label htmlFor={`${id}-${name}-${weekday}`}>{label}</Label>
      <Input
        id={`${id}-${name}-${weekday}`}
        name={`${name}-${weekday}`}
        type="time"
        value={days[weekday]![field]}
        onChange={(event) => onDay(weekday, { [field]: event.target.value })}
        {...about(`day-${weekday}`)}
      />
    </div>
  );

  return (
    <>
      {WEEKDAYS.map((weekday) => {
        const name = dayName({ weekday });
        return (
          <div
            key={weekday}
            role="group"
            aria-label={name}
            className="flex flex-col gap-2 border-t py-2 first-of-type:border-t-0 lg:flex-row lg:items-start lg:gap-6"
          >
            <Checkbox
              name={`on-${weekday}`}
              checked={days[weekday]!.on}
              onChange={(event) => onDay(weekday, { on: event.target.checked })}
              // The box stays at the start of its line, and in line with the hours once they show.
              className={cn(
                "shrink-0 justify-start self-start lg:w-36",
                days[weekday]!.on && "lg:mt-6",
              )}
            >
              {name}
            </Checkbox>
            {days[weekday]!.on && (
              <div className="flex min-w-0 flex-1 flex-col gap-1.5 pb-1">
                <div className="grid grid-cols-2 gap-3 md:grid-cols-4">
                  {time(weekday, "from", "from", t("from"))}
                  {time(weekday, "to", "to", t("to"))}
                  {time(weekday, "break-from", "breakFrom", t("breakFrom"))}
                  {time(weekday, "break-to", "breakTo", t("breakTo"))}
                </div>
                {problem(`day-${weekday}`)}
              </div>
            )}
          </div>
        );
      })}
    </>
  );
}
