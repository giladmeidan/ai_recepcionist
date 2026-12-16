import type { StaffReply } from "../api/conversations";

// A reply the owner wrote is sent by the worker a moment later, and Meta's own statuses (`delivered`, `read`) come after
// that. While one is still on its way (`queued`: no row yet, `pending`: the port has not answered) the screen draws the
// page again every 3 seconds, so the status moves in front of the owner without a reload. It stops by itself: when no
// reply is waiting, after this many tries (a minute: a reply that is still `queued` then has no worker, and the page says
// what it knows), or when the screen goes away. No React in it, so one test proves the timing.
export const REFRESH_MS = 3000;
export const MAX_REFRESHES = 20;

export const stillOnItsWay = (replies: readonly Pick<StaffReply, "delivery_status">[]): boolean =>
  replies.some(
    (reply) => reply.delivery_status === "queued" || reply.delivery_status === "pending",
  );

export function watchDelivery(
  refresh: () => void,
  options: { intervalMs?: number; maxTries?: number } = {},
): () => void {
  let tries = 0;
  const timer = setInterval(() => {
    tries += 1;
    refresh();
    if (tries >= (options.maxTries ?? MAX_REFRESHES)) clearInterval(timer);
  }, options.intervalMs ?? REFRESH_MS);
  return () => clearInterval(timer);
}
