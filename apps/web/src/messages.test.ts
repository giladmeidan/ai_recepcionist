import { describe, expect, it } from "vitest";
import en from "../messages/en.json";
import he from "../messages/he.json";

type Catalogue = { [key: string]: string | Catalogue };

// "Home.title" style keys for every leaf string of a nested catalogue.
function flatten(catalogue: Catalogue, prefix = ""): Map<string, unknown> {
  const out = new Map<string, unknown>();
  for (const [key, value] of Object.entries(catalogue)) {
    const path = prefix ? `${prefix}.${key}` : key;
    if (typeof value === "object" && value !== null) {
      for (const [k, v] of flatten(value, path)) out.set(k, v);
    } else {
      out.set(path, value);
    }
  }
  return out;
}

// Every problem as a sentence that names the key and the locale.
function catalogueProblems(catalogues: Record<string, Catalogue>): string[] {
  const flat = Object.entries(catalogues).map(([locale, c]) => [locale, flatten(c)] as const);
  const allKeys = new Set(flat.flatMap(([, keys]) => [...keys.keys()]));
  const problems: string[] = [];
  for (const [locale, keys] of flat) {
    for (const key of allKeys) {
      if (!keys.has(key)) {
        problems.push(`key "${key}" is missing in locale "${locale}"`);
      } else {
        const value = keys.get(key);
        if (typeof value !== "string" || value.trim() === "") {
          problems.push(`key "${key}" is empty in locale "${locale}"`);
        }
      }
    }
  }
  return problems;
}

describe("message catalogues", () => {
  it("have the same keys in he and en, and no empty values", () => {
    expect(catalogueProblems({ he, en })).toEqual([]);
  });
});

// The 23 strings the owner approved for T028 (brief, open question 2). Hebrew is marked for the
// owner in the task file; this only checks the keys exist so a rename cannot drop one.
const IDENTITY_KEYS = [
  "Home.signIn",
  "SignIn.pageTitle",
  "SignIn.title",
  "SignIn.email",
  "SignIn.password",
  "SignIn.submit",
  "SignIn.submitting",
  "AuthErrors.invalidCredentials",
  "AuthErrors.emailRequired",
  "AuthErrors.emailInvalid",
  "AuthErrors.passwordRequired",
  "AuthErrors.rateLimited",
  "AuthErrors.unavailable",
  "AuthErrors.generic",
  "Account.pageTitle",
  "Account.title",
  "Account.email",
  "Account.noEmail",
  "Account.userId",
  "Account.signOut",
  "Account.signingOut",
  "Account.loadError",
  "Account.retry",
];

describe("identity messages", () => {
  it.each([
    ["he", he],
    ["en", en],
  ])("%s has every sign-in and account key", (_locale, catalogue) => {
    const keys = flatten(catalogue as Catalogue);
    expect(IDENTITY_KEYS.filter((key) => !keys.has(key))).toEqual([]);
  });
});

// The strings for T031: the 12 the owner approved on 2026-11-29 (brief, open question 1) and
// `AuthErrors.passwordTooLong`, drafted in the fix pass (pending the owner).
const SIGN_UP_KEYS = [
  "Home.signUp",
  "SignIn.noAccount",
  "SignUp.pageTitle",
  "SignUp.title",
  "SignUp.submit",
  "SignUp.submitting",
  "SignUp.passwordHint",
  "SignUp.haveAccount",
  "AuthErrors.emailTaken",
  "AuthErrors.weakPassword",
  "AuthErrors.passwordTooLong",
  "AuthErrors.signUpUnavailable",
  "AuthErrors.signUpGeneric",
];

describe("sign-up messages", () => {
  it.each([
    ["he", he],
    ["en", en],
  ])("%s has every sign-up key", (_locale, catalogue) => {
    const keys = flatten(catalogue as Catalogue);
    expect(SIGN_UP_KEYS.filter((key) => !keys.has(key))).toEqual([]);
  });

  it.each([
    ["he", he],
    ["en", en],
  ])(
    "%s: the length texts take {min}, and the link texts mark one <link>",
    (_locale, catalogue) => {
      const keys = flatten(catalogue as Catalogue);
      for (const key of ["SignUp.passwordHint", "AuthErrors.weakPassword"]) {
        expect(keys.get(key), key).toContain("{min}");
      }
      for (const key of ["SignUp.haveAccount", "SignIn.noAccount"]) {
        expect(String(keys.get(key)).match(/<link>[^<]+<\/link>/g), key).toHaveLength(1);
      }
    },
  );
});

// The 21 strings of T046 Part A: the 20 the owner approved on 2026-12-01 ("Copy for the owner" in the
// task file; `Categories.barbershop` is "מספרת גברים"), plus `Dashboard.errorTitle`, approved after the
// review. T072 and T073 add their own keys.
const T046_KEYS = [
  "Businesses.pageTitle",
  "Businesses.title",
  "Businesses.empty",
  "Businesses.roleOwner",
  "Businesses.roleAdministrator",
  "Businesses.roleOperator",
  "Businesses.roleViewer",
  "Businesses.loadError",
  "Businesses.retry",
  "Categories.hair_salon",
  "Categories.barbershop",
  "Categories.nail_studio",
  "Categories.beauty_salon",
  "Categories.other",
  "Dashboard.pageTitle",
  "Dashboard.title",
  "Dashboard.timeZone",
  "Dashboard.category",
  "Dashboard.role",
  "Dashboard.loadError",
  "Dashboard.errorTitle",
];

describe("businesses and dashboard messages", () => {
  it.each([
    ["he", he],
    ["en", en],
  ])("%s has every T046 key", (_locale, catalogue) => {
    const keys = flatten(catalogue as Catalogue);
    expect(T046_KEYS.filter((key) => !keys.has(key))).toEqual([]);
  });

  it.each([
    ["he", he],
    ["en", en],
  ])("%s: the dashboard title marks one <name> tag for the business name", (_locale, catalogue) => {
    const title = String(flatten(catalogue as Catalogue).get("Dashboard.title"));
    expect(title.match(/<name><\/name>/g)).toHaveLength(1);
  });

  it("has the five categories the API knows, and the owner's Hebrew for the barbershop", () => {
    for (const catalogue of [he, en]) {
      expect(Object.keys(catalogue.Categories).sort()).toEqual(
        ["barbershop", "beauty_salon", "hair_salon", "nail_studio", "other"].sort(),
      );
    }
    expect(he.Categories.barbershop).toBe("מספרת גברים");
  });
});

// The approved wording, literally, as the task file's "Copy for the owner" table has it. A catalogue
// edit that changes one of these is a change of approved copy and must change this table with the
// owner's yes: the test exists so that it cannot happen by accident.
const APPROVED: Record<string, [he: string, en: string]> = {
  "Businesses.pageTitle": ["העסקים שלי – AI Business OS", "My businesses – AI Business OS"],
  "Businesses.title": ["העסקים שלי", "My businesses"],
  "Businesses.empty": [
    "עדיין אין לכם עסק במערכת. מתחילים ביצירת העסק הראשון.",
    "You don't have a business here yet. Start by creating your first one.",
  ],
  "Businesses.roleOwner": ["בעלים", "Owner"],
  "Businesses.roleAdministrator": ["מנהל/ת", "Administrator"],
  "Businesses.roleOperator": ["צוות", "Operator"],
  "Businesses.roleViewer": ["צפייה בלבד", "Viewer"],
  "Businesses.loadError": ["לא הצלחנו לטעון את רשימת העסקים.", "We couldn't load your businesses."],
  "Businesses.retry": ["נסו שוב", "Try again"],
  "Categories.hair_salon": ["סלון שיער", "Hair salon"],
  "Categories.barbershop": ["מספרת גברים", "Barbershop"],
  "Categories.nail_studio": ["סטודיו לציפורניים", "Nail studio"],
  "Categories.beauty_salon": ["קוסמטיקה וטיפוח", "Beauty / cosmetics"],
  "Categories.other": ["אחר", "Other"],
  "Dashboard.pageTitle": ["סקירה – AI Business OS", "Overview – AI Business OS"],
  "Dashboard.title": ["סקירה · <name></name>", "Overview · <name></name>"],
  "Dashboard.timeZone": ["אזור זמן", "Time zone"],
  "Dashboard.category": ["תחום העסק", "Business type"],
  "Dashboard.role": ["התפקיד שלכם", "Your role"],
  "Dashboard.loadError": ["לא הצלחנו לטעון את פרטי העסק.", "We couldn't load this business."],
  "Dashboard.errorTitle": ["סקירה", "Overview"],
};

describe("approved T046 copy", () => {
  it("covers exactly the T046 keys", () => {
    expect(Object.keys(APPROVED).sort()).toEqual([...T046_KEYS].sort());
  });

  it.each(Object.entries(APPROVED))(
    "%s is the approved text in he and en",
    (key, [heText, enText]) => {
      const heKeys = flatten(he as Catalogue);
      const enKeys = flatten(en as Catalogue);
      expect(heKeys.get(key)).toBe(heText);
      expect(enKeys.get(key)).toBe(enText);
    },
  );
});

// The 15 strings of T072 (the create-business page): the copy rows marked B in T046's "Copy for the
// owner", approved by the owner on 2026-12-01, final, and `CreateBusiness.loadError` (the page's
// Auth-unavailable line), approved by the owner after the build started.
const T072_KEYS = [
  "Businesses.createCta",
  "CreateBusiness.pageTitle",
  "CreateBusiness.title",
  "CreateBusiness.nameLabel",
  "CreateBusiness.timeZoneLabel",
  "CreateBusiness.categoryLabel",
  "CreateBusiness.submit",
  "CreateBusiness.pending",
  "CreateBusiness.errorNameRequired",
  "CreateBusiness.errorName",
  "CreateBusiness.errorTimeZone",
  "CreateBusiness.errorCategory",
  "CreateBusiness.errorUnavailable",
  "CreateBusiness.errorGeneric",
  "CreateBusiness.loadError",
];

// T218's new CreateBusiness copy (the onboarding layout), marked for the owner's approval in the task's build log.
const T218_KEYS = [
  "CreateBusiness.lead",
  "CreateBusiness.formTitle",
  "CreateBusiness.formLead",
  "CreateBusiness.nameHint",
  "CreateBusiness.nextTitle",
  "CreateBusiness.next.interview.title",
  "CreateBusiness.next.interview.text",
  "CreateBusiness.next.sources.title",
  "CreateBusiness.next.sources.text",
  "CreateBusiness.next.publish.title",
  "CreateBusiness.next.publish.text",
  "CreateBusiness.next.try.title",
  "CreateBusiness.next.try.text",
  "CreateBusiness.nextNote",
];

// T051's one new CreateBusiness line, approved by the owner on 2026-12-17 (Hebrew as drafted in the brief, Q4).
const T051_APPROVED: Record<string, [he: string, en: string]> = {
  "CreateBusiness.errorLimit": [
    "הגעתם למספר העסקים המרבי בחשבון אחד, ולכן העסק לא נוצר.",
    "You have reached the most businesses one account can have, so this one was not created.",
  ],
};

// T361's two lines, the brief's wording; the Hebrew waits for the owner's approval (inbox, `wording`).
const T361_DRAFTS: Record<string, [he: string, en: string]> = {
  "CreateBusiness.timeZoneIsrael": ["שעון ישראל", "Israel time"],
  "CreateBusiness.timeZoneOther": ["אזור זמן אחר", "Another time zone"],
};

const APPROVED_T072: Record<string, [he: string, en: string]> = {
  "Businesses.createCta": ["יצירת עסק חדש", "Create a business"],
  "CreateBusiness.pageTitle": ["עסק חדש – AI Business OS", "New business – AI Business OS"],
  "CreateBusiness.title": ["בואו נכיר את העסק שלכם", "Tell us about your business"],
  "CreateBusiness.nameLabel": ["שם העסק", "Business name"],
  "CreateBusiness.timeZoneLabel": ["אזור זמן", "Time zone"],
  "CreateBusiness.categoryLabel": ["תחום העסק", "Business type"],
  "CreateBusiness.submit": ["יצירת העסק", "Create business"],
  "CreateBusiness.pending": ["יוצרים את העסק…", "Creating the business…"],
  "CreateBusiness.errorNameRequired": ["צריך להזין את שם העסק.", "Enter the business name."],
  "CreateBusiness.errorName": [
    "השם יכול להכיל עד {max} תווים, ולפחות אות או ספרה אחת.",
    "The name can have up to {max} characters and needs at least one letter or digit.",
  ],
  "CreateBusiness.errorTimeZone": [
    "צריך לבחור אזור זמן מהרשימה.",
    "Choose a time zone from the list.",
  ],
  "CreateBusiness.errorCategory": ["צריך לבחור את תחום העסק.", "Choose the business type."],
  "CreateBusiness.errorUnavailable": [
    "השירות לא זמין כרגע. הפרטים שמילאתם נשמרו, נסו שוב בעוד רגע.",
    "The service is unavailable right now. Your details are still here; try again in a moment.",
  ],
  "CreateBusiness.errorGeneric": [
    "לא הצלחנו ליצור את העסק. נסו שוב.",
    "We couldn't create the business. Try again.",
  ],
  "CreateBusiness.loadError": [
    "לא הצלחנו לטעון את הדף. נסו שוב בעוד רגע.",
    "We couldn't load this page. Try again in a moment.",
  ],
};

describe("approved T072 copy", () => {
  it("covers exactly the T072 keys", () => {
    expect(Object.keys(APPROVED_T072).sort()).toEqual([...T072_KEYS].sort());
  });

  it.each(Object.entries(APPROVED_T072))(
    "%s is the approved text in he and en",
    (key, [heText, enText]) => {
      expect(flatten(he as Catalogue).get(key)).toBe(heText);
      expect(flatten(en as Catalogue).get(key)).toBe(enText);
    },
  );

  it.each([
    ["he", he],
    ["en", en],
  ])("%s: the name error takes {max}", (_locale, catalogue) => {
    expect(String(flatten(catalogue as Catalogue).get("CreateBusiness.errorName"))).toContain(
      "{max}",
    );
  });

  it.each(Object.entries(T051_APPROVED))(
    "%s is the approved T051 text in he and en",
    (key, [heText, enText]) => {
      expect(flatten(he as Catalogue).get(key)).toBe(heText);
      expect(flatten(en as Catalogue).get(key)).toBe(enText);
    },
  );

  it.each(Object.entries(T361_DRAFTS))(
    "%s is the T361 text in he and en",
    (key, [heText, enText]) => {
      expect(flatten(he as Catalogue).get(key)).toBe(heText);
      expect(flatten(en as Catalogue).get(key)).toBe(enText);
    },
  );

  it("has no CreateBusiness key beyond the approved ones", () => {
    for (const catalogue of [he, en]) {
      const keys = [...flatten(catalogue as Catalogue).keys()].filter((k) =>
        k.startsWith("CreateBusiness."),
      );
      expect(keys.sort()).toEqual(
        [
          ...T072_KEYS.filter((k) => k.startsWith("CreateBusiness.")),
          ...T218_KEYS,
          ...Object.keys(T051_APPROVED),
          ...Object.keys(T361_DRAFTS),
        ].sort(),
      );
    }
  });
});

describe("catalogueProblems", () => {
  it("names the key and the locale of a missing key, nested keys included", () => {
    const problems = catalogueProblems({
      he: { A: { b: "x" }, c: "y" },
      en: { c: "y" },
    });
    expect(problems).toEqual(['key "A.b" is missing in locale "en"']);
  });

  it("names the key and the locale of an empty value", () => {
    const problems = catalogueProblems({ he: { a: "" }, en: { a: "x" } });
    expect(problems).toEqual(['key "a" is empty in locale "he"']);
  });

  it("treats whitespace-only text as empty", () => {
    expect(catalogueProblems({ he: { a: "  " }, en: { a: "x" } })).toHaveLength(1);
  });
});

// The 9 strings of T029 part A, approved by the owner on 2026-12-02 (brief, "Owner approval"). Part B
// adds its own 12. The sent text names the tag and the argument alike, `<email>{email}</email>`.
const FORGOT_PASSWORD_KEYS = [
  "ForgotPassword.pageTitle",
  "ForgotPassword.title",
  "ForgotPassword.intro",
  "ForgotPassword.submit",
  "ForgotPassword.submitting",
  "ForgotPassword.sent",
  "ForgotPassword.sentHelp",
  "ForgotPassword.backToSignIn",
  "AuthErrors.resetUnavailable",
];

describe("forgot-password messages", () => {
  it.each([
    ["he", he],
    ["en", en],
  ])("%s has every forgot-password key", (_locale, catalogue) => {
    const keys = flatten(catalogue as Catalogue);
    expect(FORGOT_PASSWORD_KEYS.filter((key) => !keys.has(key))).toEqual([]);
  });

  it.each([
    ["he", he],
    ["en", en],
  ])(
    "%s: the sent text marks the email, and the back link marks one <link>",
    (_locale, catalogue) => {
      const keys = flatten(catalogue as Catalogue);
      expect(keys.get("ForgotPassword.sent")).toContain("<email>{email}</email>");
      expect(
        String(keys.get("ForgotPassword.backToSignIn")).match(/<link>[^<]+<\/link>/g),
      ).toHaveLength(1);
    },
  );
});

// The 12 strings of T029 part B (built in T092), approved by the owner on 2026-12-02, copied exactly
// from the brief's table. `<email>` renders as `<bdi dir="ltr">`. Pinned literally like T046's: a
// change of one is a change of approved copy and needs the owner's yes.
const APPROVED_T092: Record<string, [he: string, en: string]> = {
  "SignIn.forgotPassword": ["שכחתם את הסיסמה?", "Forgot your password?"],
  "ForgotPassword.linkInvalid": [
    "הקישור הזה כבר לא תקף. ייתכן שפג תוקפו, שכבר השתמשו בו או שנפתח בדפדפן אחר. בקשו קישור חדש.",
    "This link no longer works. It may have expired, been used already, or been opened in a different browser. Request a new one.",
  ],
  "ResetPassword.pageTitle": ["סיסמה חדשה – AI Business OS", "New password – AI Business OS"],
  "ResetPassword.title": ["בחירת סיסמה חדשה", "Choose a new password"],
  "ResetPassword.forAccount": ["לחשבון <email>{email}</email>", "For <email>{email}</email>"],
  "ResetPassword.newPassword": ["סיסמה חדשה", "New password"],
  "ResetPassword.submit": ["שמירת הסיסמה", "Save password"],
  "ResetPassword.submitting": ["שומרים…", "Saving…"],
  "ResetPassword.done": ["הסיסמה עודכנה.", "Your password has been changed."],
  "ResetPassword.continue": ["המשך", "Continue"],
  "AuthErrors.samePassword": [
    "הסיסמה החדשה צריכה להיות שונה מהקודמת.",
    "Your new password must be different from the old one.",
  ],
  "AuthErrors.resetGeneric": [
    "לא הצלחנו לשמור את הסיסמה. נסו שוב.",
    "We could not save your password. Try again.",
  ],
};

describe("approved T092 copy", () => {
  it("covers exactly the 12 keys of part B", () => {
    expect(Object.keys(APPROVED_T092)).toHaveLength(12);
  });

  it.each(Object.entries(APPROVED_T092))(
    "%s is the approved text in he and en",
    (key, [heText, enText]) => {
      expect(flatten(he as Catalogue).get(key)).toBe(heText);
      expect(flatten(en as Catalogue).get(key)).toBe(enText);
    },
  );

  it("has no ResetPassword key beyond the approved ones", () => {
    for (const catalogue of [he, en]) {
      const keys = [...flatten(catalogue as Catalogue).keys()].filter((k) =>
        k.startsWith("ResetPassword."),
      );
      expect(keys.sort()).toEqual(
        Object.keys(APPROVED_T092)
          .filter((k) => k.startsWith("ResetPassword."))
          .sort(),
      );
    }
  });
});

// T092 fix pass (S1): the last sentence of `ForgotPassword.sent` now says the link works for 5 minutes
// (Auth measures a recovery flow from the request: 300 s, no setting for it in the CLI). Chosen by the
// orchestrator under the owner's delegation, 2026-12-02. The rest of the string, and its
// `<email>{email}</email>`, are as T029 approved them.
describe("ForgotPassword.sent (T092 fix pass)", () => {
  it("is T029's text with the 5 minutes added to its last sentence", () => {
    expect(flatten(he as Catalogue).get("ForgotPassword.sent")).toBe(
      "אם קיים חשבון עם האימייל <email>{email}</email>, שלחנו אליו קישור לאיפוס הסיסמה. פתחו את הקישור בדפדפן הזה בתוך 5 דקות.",
    );
    expect(flatten(en as Catalogue).get("ForgotPassword.sent")).toBe(
      "If there is an account for <email>{email}</email>, we've sent it a link to reset the password. Open the link in this browser within 5 minutes.",
    );
  });
});

// The 4 strings of T073 (the app-shell sidebar), approved by the owner on 2026-12-01 (T046 "Owner
// approval": all 38 strings, as drafted, final), copied from the brief's table. Pinned literally like
// T046's: a change of one is a change of approved copy and needs the owner's yes.
const APPROVED_T073: Record<string, [he: string, en: string]> = {
  "Sidebar.navLabel": ["ניווט ראשי", "Main navigation"],
  // T366 (the owner's drawing) replaced T073's two headings with these.
  "Sidebar.groupReceptionist": ["המזכירה", "Receptionist"],
  "Sidebar.groupBusiness": ["העסק", "Business"],
  "Sidebar.overview": ["סקירה", "Overview"],
  "Sidebar.allBusinesses": ["כל העסקים", "All businesses"],
};

describe("approved T073 copy", () => {
  it.each(Object.entries(APPROVED_T073))(
    "%s is the approved text in he and en",
    (key, [heText, enText]) => {
      expect(flatten(he as Catalogue).get(key)).toBe(heText);
      expect(flatten(en as Catalogue).get(key)).toBe(enText);
    },
  );
});

// The strings of T214 (sign-in with an emailed code, the new look of the four auth pages). The Hebrew
// is drafted by the builder and marked for the owner in the task file; this checks the keys exist and
// that the placeholders each text needs are in it, so a rename or an edit cannot drop one.
const T214_KEYS = [
  "AuthLook.signInIntro",
  "AuthLook.signUpIntro",
  "AuthLook.showPassword",
  "AuthLook.hidePassword",
  "SignInCode.waysLabel",
  "SignInCode.wayPassword",
  "SignInCode.wayCode",
  "SignInCode.requestHint",
  "SignInCode.send",
  "SignInCode.sending",
  "SignInCode.sentTo",
  "SignInCode.code",
  "SignInCode.verify",
  "SignInCode.verifying",
  "SignInCode.resend",
  "SignInCode.resending",
  "SignInCode.resendIn",
  "SignInCode.resent",
  "SignInCode.otherAddress",
  "CodeErrors.codeFormat",
  "CodeErrors.codeWrong",
  "CodeErrors.codeExpired",
  "CodeErrors.codeUnavailable",
];

describe("emailed-code messages (T214)", () => {
  it.each([
    ["he", he],
    ["en", en],
  ])("%s has every key, and the texts keep their placeholders", (_locale, catalogue) => {
    const keys = flatten(catalogue as Catalogue);
    expect(T214_KEYS.filter((key) => !keys.has(key))).toEqual([]);
    expect(String(keys.get("SignInCode.sentTo"))).toContain("<email>{email}</email>");
    expect(String(keys.get("SignInCode.sentTo"))).toContain("{minutes");
    expect(String(keys.get("SignInCode.resendIn"))).toContain("{seconds");
  });
});

// T228: the settings screen has one name in Hebrew, in the sidebar, the tab and every link to it.
describe("the settings screen's Hebrew name", () => {
  it("is never the old one, without the article", () => {
    const old = [...flatten(he)].filter(([, value]) => String(value).includes("הגדרות מזכירה"));
    expect(old.map(([key]) => key)).toEqual([]);
  });
});
