// What the staff screen does with an action's answer (T348): the review is what is saved, a save that went unanswered
// reads the page again once the form closes, and a time off that has ended is said at its dates. There is no DOM test
// environment, so the actions' states are given by hand and the buttons' handlers are called as a click would call
// them.
import { beforeEach, describe, expect, it, vi } from "vitest";
import type { StaffView } from "../api/diary";
import {
  addTimeOffAction,
  removeTimeOffAction,
  reviewTimeOffAction,
  saveStaffAction,
  type DiaryState,
} from "../business/diary-actions";
import { catalogues, esc, html, ID } from "../test-support/businesses";
import { StaffForm } from "./diary-staff-form";
import { TimeOff } from "./diary-staff-time-off";

vi.mock("../business/diary-actions", () => ({
  addTimeOffAction: vi.fn(),
  removeTimeOffAction: vi.fn(),
  reviewTimeOffAction: vi.fn(),
  saveStaffAction: vi.fn(),
  setStaffActiveAction: vi.fn(),
}));

type Action = {
  state: DiaryState;
  pending: boolean;
  run: ReturnType<typeof vi.fn<(form: FormData) => void>>;
  reset: ReturnType<typeof vi.fn<() => void>>;
  answered?: (state: DiaryState) => void;
};
const page = vi.hoisted(() => ({
  actions: new Map<unknown, unknown>(),
  clicks: new Map<unknown, () => void>(),
  refresh: vi.fn(),
}));
const actionOf = (action: unknown) => {
  if (!page.actions.has(action)) {
    const idle: DiaryState = { status: "idle" };
    page.actions.set(action, { state: idle, pending: false, run: vi.fn(), reset: vi.fn() });
  }
  return page.actions.get(action) as Action;
};

vi.mock("./diary-staff-status", async (original) => ({
  ...(await original<typeof import("./diary-staff-status")>()),
  useDiaryAction: (action: unknown, answered?: (state: DiaryState) => void) => {
    const one = actionOf(action);
    one.answered = answered;
    return [one.state, one.run, one.pending, one.reset];
  },
}));
vi.mock("next/navigation", async (original) => ({
  ...(await original<typeof import("next/navigation")>()),
  useRouter: () => ({ refresh: page.refresh }),
}));
vi.mock("@aibos/ui", async (original) => {
  const ui = await original<typeof import("@aibos/ui")>();
  return {
    ...ui,
    Button: (props: React.ComponentProps<typeof ui.Button>) => {
      if (props.onClick) {
        const click = props.onClick as () => void;
        page.clicks.set(props.children, click);
      }
      return <ui.Button {...props} />;
    },
  };
});

const NOA = "44444444-4444-4444-8444-444444444444";
const PERSON: StaffView = {
  id: NOA,
  name: "נועה",
  is_active: true,
  employee_id: null,
  service_ids: [],
  hours: [],
  upcoming_appointments: 0,
};
// Sunday 10.1.2027 to Monday 11.1.2027 in Israel.
const ASKED = {
  staffId: null,
  startsAt: "2027-01-09T22:00:00.000Z",
  endsAt: "2027-01-11T22:00:00.000Z",
};
const REVIEWED = { status: "review", appointments: [], asked: ASKED } as DiaryState;

beforeEach(() => {
  page.actions.clear();
  page.clicks.clear();
  page.refresh.mockClear();
});

describe.each(["he", "en"] as const)("the answers of the staff screen in %s", (locale) => {
  const m = catalogues[locale].Diary;
  const timeOff = () =>
    html(
      locale,
      <TimeOff
        businessId={ID}
        timeZone="Asia/Jerusalem"
        today="2027-01-01"
        manage
        person={PERSON}
        entries={[]}
        staff={[PERSON]}
      />,
    );

  it("says and saves what was reviewed, whatever the fields hold by then", () => {
    // The fields are as they started (this person, no dates); the review was of everyone, on two days.
    actionOf(reviewTimeOffAction).state = REVIEWED;
    const out = timeOff();
    const review = /<div [^>]*data-review[^>]*>(.*?)<\/dialog>/s.exec(out)![1]!;
    expect(review).toContain(esc(m.timeOff.everyone));
    expect(review).not.toContain(PERSON.name);
    expect(review).toContain("10");
    expect(review).toContain("11");

    page.clicks.get(m.timeOff.save)!();
    const sent = actionOf(addTimeOffAction).run.mock.calls[0]![0];
    expect(Object.fromEntries(sent)).toMatchObject({
      staff_id: "",
      starts_at: ASKED.startsAt,
      ends_at: ASKED.endsAt,
    });
  });

  it("lets no field change while the review is read", () => {
    expect(timeOff()).not.toMatch(/<fieldset[^>]* disabled=""/);
    actionOf(reviewTimeOffAction).pending = true;
    expect(timeOff()).toMatch(
      /<fieldset[^>]* disabled="".*type="radio".*type="date".*type="date".*<\/fieldset>/s,
    );
  });

  it("says at the dates that a time off has ended, when the page was left past midnight", () => {
    actionOf(reviewTimeOffAction).state = REVIEWED;
    actionOf(addTimeOffAction).state = { status: "invalid", fields: ["ends_at"] };
    const out = timeOff();
    expect(out).not.toContain("data-review");
    expect(out).toContain(esc(m.timeOff.datesPast));
    expect(out.match(/<input[^>]*type="date"[^>]*aria-invalid="true"/g)).toHaveLength(2);
  });

  // The other way round (a removal clears "saved") is in the browser test: it is state of the card itself.
  it("forgets that a time off was removed once one is added", () => {
    timeOff();
    actionOf(addTimeOffAction).answered!({ status: "added", affected: [] });
    expect(actionOf(removeTimeOffAction).reset).toHaveBeenCalled();
  });

  it("says any other refusal of the save, and not nothing", () => {
    actionOf(reviewTimeOffAction).state = REVIEWED;
    actionOf(addTimeOffAction).state = { status: "invalid", fields: [] };
    expect(timeOff()).toContain(esc(m.results.error));
  });
});

describe("closing the person's form", () => {
  const onCancel = vi.fn();
  const open = () => {
    html(
      "he",
      <StaffForm
        businessId={ID}
        person={null}
        services={[]}
        onCancel={onCancel}
        onSaved={vi.fn()}
      />,
    );
    return actionOf(saveStaffAction).answered!;
  };
  const cancel = () => page.clicks.get(catalogues.he.Diary.form.cancel)!();

  it("reads the page again after a save that went unanswered, and not before", () => {
    const answered = open();
    answered({ status: "unavailable" });
    // A later answer does not say whether the first one was saved.
    answered({ status: "invalid", fields: ["name"] });
    expect(page.refresh, "not while the form is open").not.toHaveBeenCalled();
    cancel();
    expect(page.refresh).toHaveBeenCalledTimes(1);
    expect(onCancel).toHaveBeenCalled();
  });

  it("reads nothing when every save was answered", () => {
    open()({ status: "invalid", fields: ["name"] });
    cancel();
    expect(page.refresh).not.toHaveBeenCalled();
  });
});
