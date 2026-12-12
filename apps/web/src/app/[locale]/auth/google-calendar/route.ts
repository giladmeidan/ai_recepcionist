import { NextResponse, type NextRequest } from "next/server";
import { cookies } from "next/headers";
import { hasLocale } from "next-intl";
import { calendarCallback, NO_STORE } from "../../../../business/calendar-callback";
import { CALENDAR_RETURN_COOKIE } from "../../../../business/calendar-return";
import { routing } from "../../../../i18n/routing";

// Where Google returns after a calendar connect (T303, ADR-034). All of it is in `business/calendar-callback.ts`:
// this file names the route and its two methods. The fixed redirect URI has no locale (`/auth/google-calendar` is
// Hebrew's); the landing's locale is the attempt's.
export async function GET(
  request: NextRequest,
  { params }: { params: Promise<{ locale: string }> },
): Promise<Response> {
  const { locale } = await params;
  if (!hasLocale(routing.locales, locale)) return new NextResponse(null, { status: 404 });
  const returned = (await cookies()).get(CALENDAR_RETURN_COOKIE)?.value;
  return calendarCallback(request.nextUrl.searchParams, locale, returned);
}

// A HEAD is not a visit: Next would otherwise answer it by running `GET` and spend the one-time code.
export async function HEAD(): Promise<Response> {
  return new NextResponse(null, { status: 405, headers: { allow: "GET", ...NO_STORE } });
}
