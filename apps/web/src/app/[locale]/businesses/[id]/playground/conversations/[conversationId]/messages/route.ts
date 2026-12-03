import { relayMessage, type RelayParams } from "../../../../../../../../chat/relay";

// The one POST the playground makes with a message. All of it is in `chat/relay.ts`: this file only names
// the route (and so the only method it answers; every other gets Next's own 405). It is under `[locale]`, so
// the proxy refreshes the session cookie before the handler reads it.
export async function POST(
  request: Request,
  { params }: { params: Promise<RelayParams> },
): Promise<Response> {
  return relayMessage(request, await params);
}
