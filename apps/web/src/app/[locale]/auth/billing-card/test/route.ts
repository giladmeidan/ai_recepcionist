import { NextResponse, type NextRequest } from "next/server";
import { cookies } from "next/headers";
import { hasLocale } from "next-intl";
import { originIsThisHost } from "../../../../../auth/google";
import { requestOrigin } from "../../../../../auth/recovery";
import { NO_STORE, smallForm, testCardChoice } from "../../../../../business/card-return";
import { CARD_COOKIE } from "../../../../../business/card-setup";
import { routing } from "../../../../../i18n/routing";

// The form of the demo's marked test page (T460): a post from this site only, before anything is read. The rest is in
// `business/card-return.ts`; with no demo gateway it answers 404.
export async function POST(
  request: NextRequest,
  { params }: { params: Promise<{ locale: string }> },
): Promise<Response> {
  const { locale } = await params;
  if (!hasLocale(routing.locales, locale)) return new NextResponse(null, { status: 404 });
  const origin = requestOrigin(request.headers.get("origin"));
  if (!origin || !originIsThisHost(origin, request.headers)) {
    return new NextResponse(null, { status: 403, headers: NO_STORE });
  }
  const cookie = (await cookies()).get(CARD_COOKIE)?.value;
  return testCardChoice(locale, () => smallForm(request), cookie);
}
