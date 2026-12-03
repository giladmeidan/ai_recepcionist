import { unstable_rethrow } from "next/navigation";

// A server action, for `useActionState`, that answers "unavailable" when the call itself fails in the browser
// (no network, or an answer that is not an action's). Left alone, that error replaces the page, and what was
// typed is gone. Next's own errors, a redirect or a 404, go on.
export function orUnavailable<State>(
  action: (previous: State, formData: FormData) => Promise<State>,
  unavailable: (formData: FormData) => State,
): typeof action {
  // While the page is drawn on the server React needs the action itself: it writes the form so that it can
  // be sent before the JavaScript is there.
  if (typeof window === "undefined") return action;
  return async (previous, formData) => {
    try {
      return await action(previous, formData);
    } catch (error) {
      unstable_rethrow(error);
      return unavailable(formData);
    }
  };
}
