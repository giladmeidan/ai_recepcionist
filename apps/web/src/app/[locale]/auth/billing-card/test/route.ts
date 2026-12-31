import { NextResponse, type NextRequest } from "next/server";
import { cookies } from "next/headers";
import { hasLocale } from "next-intl";
import { testCardChoice } from "../../../../../business/card-return";
import { CARD_COOKIE } from "../../../../../business/card-setup";
import { routing } from "../../../../../i18n/routing";

// The form of the demo's marked test page (T460). All of it is in `business/card-return.ts`; with no demo gateway the
// API answers 404 and nothing is chosen.
export async function POST(
  request: NextRequest,
  { params }: { params: Promise<{ locale: string }> },
): Promise<Response> {
  const { locale } = await params;
  if (!hasLocale(routing.locales, locale)) return new NextResponse(null, { status: 404 });
  const form = await request.formData();
  return testCardChoice(locale, form, (await cookies()).get(CARD_COOKIE)?.value);
}
