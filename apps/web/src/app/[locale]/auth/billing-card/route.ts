import { NextResponse, type NextRequest } from "next/server";
import { cookies } from "next/headers";
import { hasLocale } from "next-intl";
import { NO_STORE, cardReturn, isVisit } from "../../../../business/card-return";
import { CARD_COOKIE } from "../../../../business/card-setup";
import { routing } from "../../../../i18n/routing";

// Where the payment provider sends the browser back after a card (T460). All of it is in `business/card-return.ts`.
export async function GET(
  request: NextRequest,
  { params }: { params: Promise<{ locale: string }> },
): Promise<Response> {
  const { locale } = await params;
  if (!hasLocale(routing.locales, locale)) return new NextResponse(null, { status: 404 });
  if (!isVisit(request.headers)) return new NextResponse(null, { status: 204, headers: NO_STORE });
  return cardReturn(locale, (await cookies()).get(CARD_COOKIE)?.value);
}

// A HEAD is not a visit: Next would otherwise answer it by running `GET`.
export async function HEAD(): Promise<Response> {
  return new NextResponse(null, { status: 405, headers: { allow: "GET", ...NO_STORE } });
}
