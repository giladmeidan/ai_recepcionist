"use server";

import { refresh } from "next/cache";
import {
  checkWhatsapp,
  connectWhatsapp,
  disconnectWhatsapp,
  type ConnectOutcome,
  type WhatsappCheckCode,
} from "../api/whatsapp";
import { redirectToSignIn } from "../auth/session";
import { openAction } from "./action-context";
import { integrationsPath } from "./sections";

// The three buttons of the WhatsApp card (T318). Each form holds `locale` and `business`; the API decides who may
// (owner and administrator) and answers for the user's own token.
//
// THE META TOKEN is read from the form, sent to the API in the connect's body and dropped: no state returned here
// holds it (a state is serialized to the browser), nothing is logged, and the form's field is emptied by React when
// the action ends.

export type WhatsappActionState =
  | { status: "idle" }
  | { status: "connect"; outcome: ConnectOutcome }
  | { status: "checked"; code: WhatsappCheckCode }
  | { status: "disconnected" }
  | { status: "invalid" | "forbidden" | "gone" | "unavailable" | "error" };

type Failure = { status: string };

function failed(result: Failure): WhatsappActionState {
  switch (result.status) {
    case "forbidden":
    case "unavailable":
    case "invalid":
      return { status: result.status };
    case "not_found":
      return { status: "gone" };
    default:
      return { status: "error" };
  }
}

// Meta's number id is digits and a token is printable characters with no space (the API checks both too).
const NUMBER_ID = /^[0-9]{1,32}$/;
const TOKEN = /^[\x21-\x7e]{1,4096}$/;

// "חיבור מספר" and "חיבור מחדש": the API asks Meta about the number with the token and stores both only when Meta
// answered for that number. A refusal is an outcome the card words; nothing was stored.
export async function connectWhatsappAction(
  _previous: WhatsappActionState,
  formData: FormData,
): Promise<WhatsappActionState> {
  const context = await openAction(formData, integrationsPath);
  if (context.status !== "ok") return context;
  const number = formData.get("phone_number_id");
  const token = formData.get("access_token");
  if (
    typeof number !== "string" ||
    typeof token !== "string" ||
    !NUMBER_ID.test(number.trim()) ||
    !TOKEN.test(token.trim())
  ) {
    return { status: "invalid" };
  }
  const result = await connectWhatsapp(context.accessToken, context.businessId, {
    phoneNumberId: number.trim(),
    token: token.trim(),
  });
  if (result.status === "unauthenticated") return redirectToSignIn(context.locale, context.path);
  if (result.status !== "ok") return failed(result);
  refresh();
  return { status: "connect", outcome: result.outcome };
}

// "בדיקת חיבור": a live check at Meta; the page is drawn again with the status it left.
export async function checkWhatsappAction(
  _previous: WhatsappActionState,
  formData: FormData,
): Promise<WhatsappActionState> {
  const context = await openAction(formData, integrationsPath);
  if (context.status !== "ok") return context;
  const result = await checkWhatsapp(context.accessToken, context.businessId);
  if (result.status === "unauthenticated") return redirectToSignIn(context.locale, context.path);
  if (result.status !== "ok") return failed(result);
  refresh();
  return { status: "checked", code: result.code };
}

// "ניתוק", after the dialog: the sealed token is deleted and the number stops being routed.
export async function disconnectWhatsappAction(
  _previous: WhatsappActionState,
  formData: FormData,
): Promise<WhatsappActionState> {
  const context = await openAction(formData, integrationsPath);
  if (context.status !== "ok") return context;
  const result = await disconnectWhatsapp(context.accessToken, context.businessId);
  if (result.status === "unauthenticated") return redirectToSignIn(context.locale, context.path);
  if (result.status !== "ok") return failed(result);
  refresh();
  return { status: "disconnected" };
}
