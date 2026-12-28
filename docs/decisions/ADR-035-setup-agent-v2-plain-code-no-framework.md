# ADR-035: Setup Agent v2 in plain code: memory, grounded replies and confirmation, no agent framework

## Status

Accepted, 12 December 2026: the owner approved `docs/plan/setup-agent-v2-design.md` with the defaults of its section 16.3
(T231 wrote it, T233 builds its first row). It amends ADR-025 decision 6 and its T224 amendment (dated note there, nothing
rewritten) and confirms ADR-007. Dated notes in ADR-007, ADR-009, ADR-010 and ADR-024 point here. Built so far: row V1 (T233),
behind `SETUP_AGENT_V2`; the rest of the design is built by its later rows.

## Context

T229 measured today's setup agent (`docs/plan/setup-agent-v2-baseline.md`): context retention 47 %, owner questions answered
0 of 21, unnecessary questions 15 %, one question asked eight turns running. The causes are in the input and the prompt, not
the model: past turns are never replayed, ASK rule 2 allows one question and nothing else, a decline is stored nowhere, and
the trust layer (`onboarding/said.py`) rightly refuses a value that is not the owner's own digits. A turn is two calls
(`interview-extract`, `interview-ask`) with one write transaction between them (ADR-025 decision 6). The owner's brief asks
for a vertical-agnostic discovery engine, the trust model unchanged, and an honest test of LangGraph against ADR-007.

## Decision

1. **Plain code, no agent framework, no new dependency.** A v2 turn is a function (`onboarding/agent.py`, the order of steps only): read, then the extract call (skipped for a bare
   yes), `said.plan`, one write transaction under the interview lock (where rule C is decided), then the reply stage (`onboarding/reply.py`). The reply stage is **one
   streamed reply call** (`interview-reply-v1`). **The first build rows have no loop.** A bounded tool round (at most 3 reply
   calls, 2 tool calls, the last call sent without tools, every extra call gated by T230's spend check) is built only with
   `search_sources`, and only on the owner's yes (V5).
2. **Memory is context, never evidence.** The model sees the last 8 exchanges (6,000 characters) from `onboarding_messages` and
   open items built by code from rows. No table, no stored summary. `said.plan` still reads this message only.
3. **A reply is grounded, sentence by sentence.** A claim of recording ("נרשם", "אושר") needs a row of that kind written this
   turn, and its numbers are that row's; a statement about what the Brain holds ("לפי מה שרשום") or about what was not recorded
   is always allowed; numbers elsewhere must be in the Brain, a row or this message of the owner, never an earlier hedge. A
   reply may carry no question. Code refuses any other reply, and the screen shows the catalog's hint.
4. **The Brain and the waiting suggestions are context blocks, not tools.** `<brain>` is already in every request.
5. **A decline or "later" is a `set_aside` that code checks** (verbatim quote, a real requirement) and writes to `passed` or
   `skipped`. A requirement the owner left unanswered waits three turns before it is asked again.
6. **Rule C.** Code picks one eligible suggestion and writes the question itself, from `one.changes` in a fixed template; the
   model writes at most a lead-in. A bare "yes" from a closed list approves that suggestion only if, **under the interview lock**,
   the stored previous reply ends with exactly the line code would write now, through `proposals/review.py` `approve` with no
   edit and no settle. It is ADR-010's tier 2 through a new channel: the Brain row keeps the suggestion's source, the owner is
   `decided_by`. `onboarding/confirm.py` is the only new importer of `review` (a `protected` import contract), and the reply
   stage cannot import it (`owner-path`). **An approval from the chat has no undo**, as on the review screen; a wrong one is
   fixed by saying the right value (OD-11). The digits rule is not relaxed.
7. **Flag `SETUP_AGENT_V2`**, process-wide, default off, read when the turn is claimed. Both flows use the same tables; v1 is
   removed only by a later row after the owner's yes.
8. **The v2 engine files read the vertical only through the template and a catalog passed as an argument**: fields `topic`,
   `discovery`, `kind_group`, `confirmable`; a grep test and a toy-catalog test enforce it. `catalog_for(vertical)`, `progress`
   and the chapter set stay salon-shaped and are left to the second-vertical project. No plugin system.
9. `receptionist/loop.py` is not touched. A loop shared with the receptionist is not built (OD-5 asks).
10. Chapters (O1) are the owner's decision; the design specifies both answers and no row assumes either.

## ADR-007's trigger, tested

ADR-007 says to revisit a framework "when a third flow requires hand-written checkpoint-and-resume logic that duplicates the
first two". The flows are the receptionist turn and the setup turn. The v2 setup turn has **no state between calls but rows**:
the lock and the claim serialise it, `message_key` makes it idempotent, a cut turn is closed `interrupted` and retried as a new
turn (`docs/plan/setup-agent-v2-design.md` §10). A tool round is in memory inside one turn and ends with it. v2 adds no
checkpoint or resume code, so the trigger is **not met**. **LangGraph is not adopted** and ADR-007 is confirmed, not superseded.

## Consequences

Good:

- The T229 gaps are closed by prompts, context and code that fits today's modules; the trust layer's functions are unchanged.
- No dependency to learn; every step is a function a test can call; v1 and v2 can be compared on the same tables.
- A turn costs about 2 to 6 times today's (0.0006 to 0.0017 USD against 0.0003) and stays within T230's overshoot bound.

Bad:

- Two flows exist until v1 is removed; the shared helpers must not change v1's behaviour (the unchanged v1 suites prove it).
- Rule C is a new path to an approval. It is narrow, fails closed and needs a security review. A wrong "yes" approves a value
  that code's own line showed, **and there is no undo for it**: the approval path has none (`proposals/review.py:29`). The
  owner states the right value, which is an undoable owner change. Whether to build an undo is OD-11, default no.
- Hedged and deferred answers live only in the window, so they are forgotten after 8 exchanges (OD-3 keeps them).
- The flag is per process, so the end-to-end tests need a second Playwright project (OD-4 would remove it).

## Dated note, 14 December 2026 (T237, row V4)

O1 was answered by the owner on 2026-12-12 (design section 4.6): the chapters stay on the screen, the agent is not held to them.
Built in T237, in the same two-call turn, with no migration and no new route: the candidates are ranked across chapters
(`rank_v2`, the follow-up first, this chapter's, then at most three from other parts); the open question stands while it is a
candidate in any chapter (`read_open_question(v2=True)`); a chapter that has nothing left makes the reply call with no
candidates and the `chapter_end` note (`interview-reply-v7`), and the screen keeps the message box under the end card. The model
still proposes and code decides: a pick outside the code's list is `off_list`, a question where none is allowed is
`question_when_none`, and a refused chapter-end reply ends in v1's `chapter_done` look. Flag off: v1, byte for byte.

## Dated note, 28 December 2026 (T236)

The extraction (`interview-extract-v9`) returns one more list, `like_days`: two weekdays, the owner's quote and `hedged`, with no
field a time fits in. Code checks it (`said.add_day_copies`) and copies the day from the Brain into a suggestion
(`inferred.suggest_day_copies`), so the model proposes and code decides, and no copied number depends on the model. A change of
part of a day is completed from the Brain in the turn's write (`owner.say_facts(partial_days=True)`, set by the v2 turn only).
A copy that a waiting value stood in the way of is closed by code, not by the model: a template sentence and, when rule C
allows that value, its offer line, with no reply call. Rule C itself is unchanged: the line stays the reply's last line.

## Alternatives considered

- **LangGraph.** The one thing it adds, checkpoint and resume, duplicates rows we already keep; it brings a dependency and a
  second persistence story. Rejected, as in ADR-007.
- **A stored conversation summary.** A model-written summary of what the owner said would re-enter as a fact and need the
  extraction's checks again. Rejected.
- **A context table.** A migration, RLS and a drift risk, to store what the rows already say. Rejected.
- **One call instead of two.** The reply must be worded after the write, from the rows it made; one call cannot see them.
- **A tool loop from day one.** Costs a call per round and widens the cap's bound; nothing in T229 needs it. Deferred to V5.
- **The Brain and suggestions as tools.** The Brain is already in the request and cached; an unlooked-at conflict would be a
  re-ask. Context chosen (OD-10 asks).
- **Searching sources.** ADR-009 rejected keyword search over chunks for the receptionist, which answers from a snapshot. The
  setup agent has no snapshot yet, and `search_sources` is a substring read over rows that exist, owner-session only (V5).
- **Relaxing the digits rule, or approving through the owner tier.** Both turn a model's arithmetic into a trusted fact. Rejected.

## Revisit when

A third flow needs hand-written checkpoint-and-resume; or a reply needs more than three model calls; or the conversation
eval's retention stays under 95 % with references older than eight exchanges (a summary or OD-3); or a Brain's render passes
40,000 characters (a `read_brain` tool); or a second vertical template is written (generic checks, template version 2); or
confirmations are wrong at a rate the owner will not accept (tighten rule C or remove it).
