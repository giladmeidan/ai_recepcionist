// Deadlines for the calls to Supabase Auth. Without them a hung or unreachable Auth blocks every
// request of a user whose session needs a refresh (auth-js retries a failed refresh for about 25
// seconds, and the proxy runs on every page), and the "unavailable" states arrive far too late.
// Both are well under the API call's 8 second timeout.

// One HTTP call to Auth.
export const AUTH_FETCH_TIMEOUT_MS = 3000;
// One `getClaims()`: it may make several calls (a refresh with retries, the keys).
export const AUTH_DEADLINE_MS = 4000;

// The proxy tells the page that Auth did not answer in time, so the page does not wait again. The
// proxy deletes whatever value the client sent and sets it only itself.
export const AUTH_DOWN_HEADER = "x-aibos-auth-down";

export class AuthTimeoutError extends Error {
  override name = "AuthTimeoutError";
}

// A `fetch` whose every call aborts after `timeoutMs`. Given to the Supabase client as
// `global.fetch`. `base` is for tests; the default is the global `fetch` at the time of the call.
export function createTimeoutFetch(
  timeoutMs: number = AUTH_FETCH_TIMEOUT_MS,
  base?: typeof fetch,
): typeof fetch {
  return (input, init) => {
    const timeout = AbortSignal.timeout(timeoutMs);
    const signal = init?.signal ? AbortSignal.any([init.signal, timeout]) : timeout;
    return (base ?? globalThis.fetch)(input, { ...init, signal });
  };
}

// Stops waiting for `promise` after `ms`. The call itself is not cancelled (auth-js keeps its own
// retry loop going), but each call it makes is bounded by `createTimeoutFetch`.
export function withDeadline<T>(promise: Promise<T>, ms: number = AUTH_DEADLINE_MS): Promise<T> {
  let timer: ReturnType<typeof setTimeout> | undefined;
  const deadline = new Promise<never>((_resolve, reject) => {
    timer = setTimeout(() => reject(new AuthTimeoutError(`no answer in ${ms} ms`)), ms);
  });
  return Promise.race([promise, deadline]).finally(() => clearTimeout(timer));
}
