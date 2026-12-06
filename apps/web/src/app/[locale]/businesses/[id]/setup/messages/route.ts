import { relayInterview, type InterviewRelayParams } from "../../../../../../chat/relay";

// The one POST the setup screen makes with an answer (T203). All of it is in `chat/relay.ts`: this file only names
// the route (and so the only method it answers). It is under `[locale]`, so the proxy refreshes the session cookie
// before the handler reads it.
export async function POST(
  request: Request,
  { params }: { params: Promise<InterviewRelayParams> },
): Promise<Response> {
  return relayInterview(request, await params);
}
