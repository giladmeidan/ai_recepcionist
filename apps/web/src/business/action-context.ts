import "server-only";
import { AuthUnavailableError, requireUser } from "../auth/session";
import { localeOf } from "../auth/form-input";
import type { AppLocale } from "../i18n/locale";
import { parseBusinessId } from "./id";

// The start of every server action that writes to one business. The form holds two hidden fields:
// `locale` (it only picks the language of a redirect) and `business`, the id. A forged id gains nothing:
// the API answers for the user's own token. With no session this redirects to sign-in, and from there back
// to `pathOf(id)`, the page the form is on; the same path is for `redirectToSignIn` when the API then
// refuses the token.
export type ActionContext =
  | {
      status: "ok";
      locale: AppLocale;
      businessId: string;
      path: string;
      accessToken: string;
      userId: string;
    }
  // Auth is down: say so and keep what was typed. A redirect would look like a sign-out.
  | { status: "unavailable" }
  | { status: "error" };

export async function openAction(
  formData: FormData,
  pathOf: (businessId: string) => string,
): Promise<ActionContext> {
  const locale = localeOf(formData);
  const businessId = parseBusinessId(formData.get("business"));
  if (businessId === null) return { status: "error" };
  const path = pathOf(businessId);
  try {
    const { accessToken, claims } = await requireUser(locale, path);
    return { status: "ok", locale, businessId, path, accessToken, userId: claims.sub };
  } catch (error) {
    if (error instanceof AuthUnavailableError) return { status: "unavailable" };
    throw error;
  }
}
