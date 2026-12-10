import "server-only";
import { cookies } from "next/headers";
import { readProposals, type BrainChange } from "../api/proposals";
import type { ChangeKind } from "./entries";
import { UUID_PATTERN } from "./id";
import { APPROVED_COOKIE, SAVED_COOKIE } from "./saved-cookie";

// Which change a save made, so that the page it ends on can offer to undo exactly that one. The answer of a save
// does not name it, so the last changes are read before and after.

// What was saved: the kind, and for one entry of a list which one (`added`: a new one, whose id is not known).
export type Saved = { kind: ChangeKind; entry?: { id: string } | "added" };

// The one change that is new since `before`, is this person's and is of what was saved; null when there is none
// or it is not certain. So a save that changed nothing offers nothing, what somebody else saved at the same
// moment is never offered (`changed_by`), and neither is either of two saves of one thing that the same person
// made at once in two tabs. The lists are newest first, so what is new stands before the newest that was there:
// an older change that moved up because one was undone in between stands after it. When that one is gone, how
// far "new" goes is not known.
export function changeOf(
  saved: Saved,
  userId: string,
  before: readonly BrainChange[],
  after: readonly BrainChange[],
): string | null {
  const newest = before[0];
  const end = newest
    ? after.findIndex((change) => change.change_id === newest.change_id)
    : after.length;
  const { entry } = saved;
  const found = after
    .slice(0, Math.max(end, 0))
    .filter(
      (change) =>
        change.changed_by === userId &&
        change.kind === saved.kind &&
        change.undoable &&
        (entry === undefined ||
          change.entries.some((changed) =>
            entry === "added" ? changed.what === "added" : changed.entry_id === entry.id,
          )),
    );
  return found.length === 1 ? found[0]!.change_id : null;
}

// Reading the changes is for the offer only: a save neither waits long for it nor fails with it.
const TIMEOUT_MS = 2000;

// Runs `save` between the two reads. `change` is null when the save did not succeed, too.
export async function withChange<R extends { status: string }>(
  who: { accessToken: string; businessId: string; userId: string },
  saved: Saved,
  save: () => Promise<R>,
): Promise<{ result: R; change: string | null }> {
  const read = async () => {
    const options = { timeoutMs: TIMEOUT_MS };
    const answer = await readProposals(who.accessToken, who.businessId, options);
    return answer.status === "ok" ? answer.proposals.changes : null;
  };
  const before = await read();
  const result = await save();
  if (result.status !== "ok" || before === null) return { result, change: null };
  const after = await read();
  return { result, change: after && changeOf(saved, who.userId, before, after) };
}

// --- over a redirect ------------------------------------------------------------------------------

// A save or a delete of a list's entry ends on the list's page, where no answer of the action arrives. So the
// change goes there in a cookie of that page's own address, which the page deletes as soon as it is shown
// (`SavedNotice`). It holds an id and no text, and gives nobody a right: the API checks every undo.
export type SavedNote = { what: "saved" | "deleted"; change: string };

const ONE_PAGE = { maxAge: 60, sameSite: "strict" } as const;

export async function rememberChange(path: string, note: SavedNote): Promise<void> {
  const store = await cookies();
  store.set(SAVED_COOKIE, `${note.what}.${note.change}`, { path, ...ONE_PAGE });
}

export async function rememberedChange(): Promise<SavedNote | null> {
  const [what, change = ""] = ((await cookies()).get(SAVED_COOKIE)?.value ?? "").split(".");
  if ((what !== "saved" && what !== "deleted") || !UUID_PATTERN.test(change)) return null;
  return { what, change };
}

// A suggestion that was approved on its own page ends on the first one, which says so. Nothing can be undone there.
export async function rememberApproval(path: string): Promise<void> {
  (await cookies()).set(APPROVED_COOKIE, "1", { path, ...ONE_PAGE });
}

export const rememberedApproval = async (): Promise<boolean> =>
  (await cookies()).get(APPROVED_COOKIE) !== undefined;
