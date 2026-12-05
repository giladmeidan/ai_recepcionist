import "server-only";
import { cache } from "react";
import {
  readInterview,
  readSession,
  readStatus,
  type InterviewView,
  type OnboardingSession,
  type OnboardingStatus,
} from "../api/onboarding";
import { AuthUnavailableError, redirectToSignIn, requireUser } from "../auth/session";
import type { AppLocale } from "../i18n/locale";
import { setupPath } from "./paths";

// What the setup screen needs from the API: the session, how ready the Brain is, and the interview as stored. The
// layout above has already decided the 404 of the business and the sign-in; what is left here is the page's own
// error state. One of the three missing is that state: the screen is not drawn half.
export type SetupData =
  | { status: "error" }
  | {
      status: "ok";
      session: OnboardingSession;
      readiness: OnboardingStatus;
      interview: InterviewView;
    };

export async function loadSetup(locale: AppLocale, businessId: string): Promise<SetupData> {
  const path = setupPath(businessId);
  let accessToken: string;
  try {
    ({ accessToken } = await requireUser(locale, path));
  } catch (error) {
    if (error instanceof AuthUnavailableError) return { status: "error" };
    throw error;
  }
  const [session, readiness, interview] = await Promise.all([
    readSession(accessToken, businessId),
    readStatus(accessToken, businessId),
    readInterview(accessToken, businessId),
  ]);
  if ([session, readiness, interview].some((one) => one.status === "unauthenticated")) {
    return redirectToSignIn(locale, path);
  }
  if (session.status !== "ok" || readiness.status !== "ok" || interview.status !== "ok") {
    return { status: "error" };
  }
  return {
    status: "ok",
    session: session.session,
    readiness: readiness.readiness,
    interview: interview.interview,
  };
}

// How ready the Brain is, for a page that can be drawn without it (the publish warning of "מוח עסקי", the
// dashboard's link). Null when it could not be read. Short: every such page waits for it.
const OPTIONAL_TIMEOUT_MS = 2000;

export const loadReadiness = cache(async (locale: AppLocale, businessId: string) => {
  try {
    const { accessToken } = await requireUser(locale, `/businesses/${businessId}`);
    const result = await readStatus(accessToken, businessId, { timeoutMs: OPTIONAL_TIMEOUT_MS });
    return result.status === "ok" ? result.readiness : null;
  } catch (error) {
    if (error instanceof AuthUnavailableError) return null;
    throw error;
  }
});

export const loadSession = cache(async (locale: AppLocale, businessId: string) => {
  try {
    const { accessToken } = await requireUser(locale, `/businesses/${businessId}`);
    const result = await readSession(accessToken, businessId, { timeoutMs: OPTIONAL_TIMEOUT_MS });
    return result.status === "ok" ? result.session : null;
  } catch (error) {
    if (error instanceof AuthUnavailableError) return null;
    throw error;
  }
});
