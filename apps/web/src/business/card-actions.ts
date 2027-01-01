"use server";

import { cookies } from "next/headers";
import { redirect } from "next/navigation";
import { startCardSetup } from "../api/billing";
import { redirectToSignIn } from "../auth/session";
import { getPathname } from "../i18n/navigation";
import { openAction } from "./action-context";
import {
  CARD_COOKIE,
  CARD_COOKIE_SECONDS,
  CONSENT_VERSION,
  cardCookieValue,
  isCardPageAddress,
  type CardStartState,
} from "./card-setup";
import { billingCardPath } from "./sections";

// "המשך להזנת הכרטיס" (T460). The API decides who may (owner and administrator) and whether a card can be added here,
// records the consent and answers the provider's address. The sealed attempt goes into an httpOnly cookie, and the
// browser is sent to that address and nowhere else.
export async function startCardSetupAction(
  _previous: CardStartState,
  formData: FormData,
): Promise<CardStartState> {
  const context = await openAction(formData, billingCardPath);
  if (context.status !== "ok") return context;
  if (formData.get("consent") !== "yes") return { status: "consent_missing" };
  const result = await startCardSetup(context.accessToken, context.businessId, CONSENT_VERSION);
  switch (result.status) {
    case "ok":
      break;
    case "unauthenticated":
      return redirectToSignIn(context.locale, context.path);
    case "forbidden":
    case "unavailable":
      return { status: result.status };
    case "not_found":
      return { status: "gone" };
    default:
      return { status: "error" };
  }
  const { redirectUrl, attempt, testPage } = result.value;
  if (!isCardPageAddress(redirectUrl, testPage, context.businessId)) return { status: "error" };
  (await cookies()).set(
    CARD_COOKIE,
    cardCookieValue({ locale: context.locale, businessId: context.businessId, attempt }),
    { httpOnly: true, sameSite: "lax", path: "/", maxAge: CARD_COOKIE_SECONDS },
  );
  // Outside any try: `redirect` works by throwing. A server action's redirect is a 303.
  return redirect(
    testPage ? getPathname({ href: redirectUrl, locale: context.locale }) : redirectUrl,
  );
}
