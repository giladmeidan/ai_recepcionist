import {
  suggestGiftRoute,
  type SuggestParams,
} from "../../../../../../../business/diary-gift-route";

// The one POST of the gift's page for the AI's suggestion (T373). All of it is in `business/diary-gift-route.ts`. It is
// under `[locale]`, so the proxy refreshes the session cookie before the handler reads it.
export async function POST(
  request: Request,
  { params }: { params: Promise<SuggestParams> },
): Promise<Response> {
  return suggestGiftRoute(request, await params);
}
