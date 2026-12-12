# Setup Agent v2 — technical design (T231)

| | |
|---|---|
| Status | **Draft for the owner's approval.** Steps 1 of 3 written (sections 1 to 6); sections 7 to 16 are placeholders for steps 2 and 3. No build row starts before the owner approves. |
| Code read at | branch `task/T231-setup-agent-v2-design`, main at `5d6cb929` (T229). Every claim below was re-read in the code on 2026-12-12; where the audit differs, section 4.8 says so. |
| Inputs | `docs/plan/setup-agent-v2-audit.md` (the audit), `docs/plan/setup-agent-v2-baseline.md` (T229's baseline), `tasks/T230-setup-spend-cap.md`, the owner's request `tasks/evidence/T231/owner-request-2026-12-12.md` (binding), his brief `setup-agent-v2-claude-code-plan.md` (outside the repo). |
| To come | `docs/decisions/ADR-035-setup-agent-v2-on-a-shared-bounded-loop.md` (step 3). |
| Paths | A path that starts with `onboarding/`, `brain/`, `proposals/`, `receptionist/`, `llm/`, `sources/`, `snapshots/` or `audit/` is under `apps/api/src/aibos_api/modules/`. `core/` is under `apps/api/src/aibos_api/`. `file:N` is a line of that file at the head of this branch. |

## Contents

| § | Section | Criterion | Written in |
|---|---|---|---|
| 1 | Product behaviour | (goal) | step 1 |
| 2 | The v2 turn | 2 | step 1 |
| 3 | Components: reuse, extend, new | 1, 2 | step 1 |
| 4 | Decisions D1 to D7 | 3 | step 1 |
| 5 | The engine and the domain configuration | owner requirement 2 | step 1 |
| 6 | The trust boundary, and D5's confirmation rule | 4 | step 1 |
| 7 | T229 map: every failed check and metric to a change, a row and a check | 5 | step 3 |
| 8 | Read tools: Brain, suggestions and conflicts, source search | 6 | step 2 |
| 9 | Limits and cost | 7 | step 2 |
| 10 | Persistence, recovery, rollback | 8 | step 2 |
| 11 | Evaluation plan | 9 | step 2 |
| 12 | Frontend and API contracts | 10 | step 2 |
| 13 | Paper test: property management | 11 | step 2 |
| 14 | Hebrew example conversations | 12 | step 3 |
| 15 | ADR-035, amendments, non-goals | 13 | step 3 |
| 16 | Build rows and questions for the owner | 14 | step 3 |

Owner decisions raised so far (each is marked **Owner decision** where it arises; none is decided here):

| Id | Question | Where | Default if the owner says nothing |
|---|---|---|---|
| O1 | Chapters become a progress display only (no server gate, no forced "ממשיכים")? | 4.6 | Both answers are specified; no build row assumes either |
| OD-2 | A migration of two nullable columns on `onboarding_messages` (`confirms`, `confirmed_ids`) so D5 stores exactly what a reply asked the owner to confirm | 6.3 | No migration: D5 derives the target from stored rows, and fails closed |
| OD-3 | A migration that stores what an answer left unsaid (hedged, deferred) so it survives past K turns | 4.1 | No migration: it is forgotten after K turns |
| OD-4 | Per-business scope for the v2 flag (a column or a table) | 4.7 | One flag for the whole API process |
| OD-5 | Touch `receptionist/loop.py` to share two helpers with the setup loop (the owner's brief 13.6 says not to change the receptionist unless a task needs it) | 3 | Do not touch it: the setup loop carries its own copy of about 40 lines |
| O4 | The Hebrew voice of the examples and of the closed list of "yes" words | 6.3, 14 | Builder drafts, marked as drafts |

---

## 1. Product behaviour

What the owner experiences, in one page. Hebrew examples with annotations come in step 3 (§14).

- **A conversation, not a form.** The agent remembers the last few turns. "בדקתי עם שרון, זה 550 סופי" is understood as the price of the
  straightening the owner was unsure about three turns ago (T229 `resolved-price`).
- **It acknowledges what was recorded, and only that.** "החלקה: 550 ₪" is said only when code wrote that row this turn; the echo pill with undo
  stays the authority. A value that is only waiting for review is never called "recorded".
- **It answers the owner's questions from the Brain.** "מה היא תענה אם ישאלו על ביטול?" is answered from what the Brain holds, or with an honest
  "עוד לא יודעים": it does not answer with the next interview question (T229: 0 of 21 today).
- **It may ask nothing.** "תודה" gets a short reply and no question. Otherwise one question, about something still missing.
- **It does not push what the owner set aside.** "שישי עוד לא החלטנו" and "את המייל אני לא רוצה לתת, תדלגו" are kept (as put off or passed) and not asked again.
- **It does not repeat itself.** A question the owner did not answer goes to the back for a few turns (T229: `location.phone` asked eight times in a row).
- **It checks with a "yes".** When a value is not the owner's own digits ("תספורת גברים כמו נשים פחות 50"), the agent shows the one value it would write and asks; a
  bare "כן" approves that suggestion. The digits rule is not relaxed (§6.3).
- **Chapters** are, under **O1** = yes, a progress display and the clean-chat grouping; the agent follows the owner across topics (§4.6).
- Nothing the owner sees today is taken away: the echo with undo, the answer panels, the suggestions in "מוח עסקי", the readiness meter, the retry and
  the stream all stay (§12 in step 2 lists each contract).

## 2. The v2 turn

```mermaid
flowchart TD
  O[Owner message] --> C[claim + interview lock<br/>messages.begin_turn: unchanged]
  C --> R[read tx: cap, recent turns, Brain, nones,<br/>session, coverage, pending suggestions]
  R --> Y{bare yes, and rule C<br/>finds one target?}
  Y -- yes --> W
  Y -- no --> X[extract call v7:<br/>recent turns as context only]
  X --> P[said.plan on THIS message only<br/>+ set_aside check]
  P --> W[ONE write tx under the lock: say_facts, say_none,<br/>suggest_inferred, skip or pass, confirm]
  W --> E[recorded event: counts, as today]
  E --> N[plan the reply, code only:<br/>candidates, confirm target, recorded rows,<br/>open items, recent turns]
  N --> L[reply loop, bounded:<br/>reply call, optional read tools, step 2]
  L --> G{guards: grounded claims,<br/>one question, on the list}
  G -- refused --> F[fallback code, hint on screen]
  G -- ok --> S[ending stored:<br/>append_ending]
  F --> S
```

One turn, step by step. The trust path (T1 to T5) keeps today's order; what is new is memory, the reply and the confirmation.

| # | Step | Reuses, or is new |
|---|---|---|
| T0 | The route claims the turn in its own transaction, takes a runner slot, reads the v2 flag once (D7), and starts the turn task | Reuse: `onboarding/router.py:252` `send_interview_message`, `:279` `_claim`; `onboarding/messages.py:455` `begin_turn`; `core/turns.py:34`. New: the flag read (`core/settings.py:125` is its neighbour) |
| T1 | One short read transaction: the open-turn check, **the daily cap** (`SetupCapReached`), the Brain, the nones, the session, coverage, the pending suggestions, the recent turns | Extends `onboarding/interview.py:342` `_context` (the cap check at `:353-357` is unchanged). New: `messages.read_recent` (bounded), `proposals/reads.read_pending` |
| T2 | Code only: is the owner's message a bare "yes", and does rule C (§6.3) find exactly one suggestion it confirms? If so, no extract call | New: `onboarding/confirm.py`. Reuses `proposals/rules.py:189` `foresee`, `sources/verify.py:203` `numbers_shown`, `:229` `name_shown` |
| T3 | The extract call (`interview-extract-v7`): the same output as today plus `set_aside`; it sees the recent turns as context | Extends `onboarding/prompts.py:509` `extract_request`, `:156` `Extraction`. The model call goes through `LLMPort` |
| T4 | Code decides: `plan(extraction, turn.text, brain)` on THIS message only; `set_aside` checked the same way | Reuse unchanged: `onboarding/said.py:364` `plan`. New: `said.set_aside` |
| T5 | ONE write transaction under the interview lock, only while the turn is open, never cut by the deadline: said facts, nones, inferred suggestions (as today), then put-off or passed requirements, then the confirmation | Extends `onboarding/interview.py:366` `_write`, `:413` `_write_whole`. Reuse: `proposals/owner.py:566` `say_facts`, `:499` `say_none`; `onboarding/inferred.py:36`; `onboarding/sessions.py:428` `skip`. New: `sessions.pass_requirement`, `confirm.apply` (calls `proposals/review.py:430` `approve`) |
| T6 | `recorded` is sent (counts only) | Reuse unchanged: `onboarding/events.py:20` |
| T7 | Code plans the reply from rows: the candidates (D3), the confirm target, the recorded rows (D2), the open items and the recent turns (D1) | Extends `onboarding/interview.py:450` `_next`, `:486` `_asking`; `onboarding/status.py:95` `candidates_of`; `onboarding/prompts.py:542` `Recorded` |
| T8 | The reply loop: one streamed reply call (`interview-reply-v1`), and read tools if the model asks for one (step 2). Bounded in calls, tool calls and time (step 2, §9) | New: `onboarding/agent.py`. Reuses `llm/runner.py:163` `CallRunner` (budget reservation, `llm_calls` row), `onboarding/interview.py:226` `AskStreamer` pattern |
| T9 | Guards on the reply text; a refused reply becomes a `fallback` code with no text, and the turn still ends `replied` (the answer is already in) | Extends `onboarding/said.py:495` `claims_a_record`, `:482` `is_off_list`, `:514` `asks_more_than_one` |
| T10 | The ending is stored, listing what T5 committed | Reuse unchanged: `onboarding/messages.py:538` `append_ending` |

What does not change: the claim, the lock, the 90 s deadline (`onboarding/interview.py:153`), what T5 may write, what an ending lists, the cancellation and
`interrupted` handling (`:596`, `:611-615`), and the rule that an exception's text is never stored.

## 3. Components: reuse unchanged, extend, new

Labels: **reuse unchanged** (no diff in a build row); **extend** (a build row changes the file, shown as "what"); **new** (a file or function that does not
exist; "why" says why existing code cannot do it). A file may carry two labels, one per function.

### 3.1 `onboarding/`

| Part | Path | Label | What, or why new |
|---|---|---|---|
| Said and inferred: the evidence half | `onboarding/said.py:364` `plan`, `:214` `is_verbatim`, `:233` `is_hedged`, `:320` `digits_shown`, `:417` `takes_the_none_back` | reuse unchanged | The only function that decides what the owner said. Its signature takes this turn's message and the Brain, nothing else (§6.1) |
| Said: the reply half | `onboarding/said.py:495` `claims_a_record`, `:473` `chosen`, `:482` `is_off_list`, `:510` `asks_a_question`, `:514` `asks_more_than_one` | extend | A claim word is allowed when a row of this turn backs it (D2); `asks: "none"` is legal and then the text holds no question (D3). Today every claim word is refused |
| Set-aside check | `onboarding/said.py` (new function `set_aside`) | new | No code reads "I will not give this" or "later" from a message; it needs the verbatim check and the catalog, not the hedge check (D3) |
| Inferred | `onboarding/inferred.py:36` `suggest_inferred` | reuse unchanged | The contract `owner-path` (`pyproject.toml`) keeps it away from `proposals.owner` and `review` |
| The turn | `onboarding/interview.py:565` `finish_turn`, `:366` `_write`, `:342` `_context`, `:450` `_next` | extend (v1 path stays as it is) | v2 adds steps to `_context` and `_write` and shares them; the v1 reply path (`_asking`, `_question`) is untouched until a removal row |
| The v2 turn function | `onboarding/agent.py` | new | `finish_turn` is welded to the two-call shape: `_asking` hands three candidates to a one-sentence question, `_question` refuses anything else, and the docstring at `:1-66` documents that shape. A flag inside it would put two flows in one function. The new file holds only the v2 steps T2, T7 to T9 and calls the shared helpers |
| The "yes" rule | `onboarding/confirm.py` | new | The only new importer of `proposals.review`. No code today turns an owner's reply into an approval. Kept in its own file so the contract `owner-path` can name who may and may not reach it (§6.2) |
| Messages | `onboarding/messages.py:455` `begin_turn`, `:538` `append_ending`, `:175` `lock`, `:228` `is_open`, `:234` `last_reply`, `:83` `RecordedChange` | reuse unchanged | The claim, the lock and the ending carry v2 unchanged |
| Messages: the read | `onboarding/messages.py:187` `read_rows` | extend | It reads EVERY row of the business each turn (`order by seq`, no limit). v2 adds `read_recent(turns=K)` beside it; v1 keeps `read_rows` |
| Prompts | `onboarding/prompts.py:53` versions, `:218` `EXTRACT_RULES`, `:279` `ASK_RULES`, `:415` `render_brain`, `:383` `escape`, `:362` `TOPICS` | extend | `extract-v7` (adds `<recent_turns>` and `set_aside`) and a new `interview-reply-v1` (a new output model `Reply`: `asks` may be `none`, plus `acknowledges` and `confirms`); `render_brain` and `escape` reused; `TOPICS` moves into the template (§5). v1's two prompts stay for the flag-off path |
| Status and candidates | `onboarding/status.py:95` `candidates_of`, `:198` `read_coverage`, `:152` `status_of` | extend (`candidates_of`), reuse unchanged (the others) | A v2 ranking without the chapter filter (O1 yes), with the cooldown (D3) and with `source_usually_answers` last again |
| Chapters | `onboarding/chapters.py:50` `CHAPTER_GROUPS`, `:116` `next_chapter` | reuse unchanged | Under both O1 answers the stored chapter and its moves stay (rollback, §4.6) |
| Sessions | `onboarding/sessions.py:428` `skip`, `:266` `move_chapter`, `:220` `_check_riders` | reuse unchanged | `skip` is the put-off writer; `move_chapter` still reopens a requirement |
| Sessions: pass | `onboarding/sessions.py` (new function `pass_requirement`) | new | Only `move_chapter` writes `passed`, and only with a move. A decline of an optional question made in chat has no writer |
| Open question | `onboarding/question.py:159` `_standing`, `:203` `read_open_question`, `:231` `prompt_line` | extend | After a reply that asked nothing the open question is null (today it falls back to the first candidate's hint, which would put a question card under a "תודה" reply) |
| Panels | `onboarding/panels.py:165` `check` | reuse unchanged | The model's panel is checked against the catalog as today |
| Events | `onboarding/events.py:20` `InterviewRecorded` | extend (additive) | A `confirmations` count, default 0, if the owner wants the progress line to say it (step 2 decides, §12) |
| Router | `onboarding/router.py:252` `send_interview_message` | extend | Reads the flag once, runs v1 or v2; the same stream and the same claim |
| Settings screen agent | `onboarding/preferences.py` | reuse unchanged | A separate flow; listed in the `owner-path` contract |

### 3.2 `brain/`

| Part | Path | Label | What, or why new |
|---|---|---|---|
| Catalog and template | `brain/catalog.py:228` `Requirement`, `:298` `Catalog`, `:391` `salon_catalog` | extend | The template gets a topic line per requirement, a discovery block and a loader keyed by vertical (§5) |
| Coverage | `brain/coverage.py:289` `coverage` | reuse unchanged | Pure. Its `candidates` (`:349-354`) already list every missing, unblocked requirement of every group, ranked; the chapter filter is `onboarding`'s |
| Nones | `brain/nones.py:136` `read_nones` | reuse unchanged | No decline is written as a none (D3) |
| Service | `brain/service.py` `read_brain`, `READERS`, `WRITERS` | reuse unchanged | The Brain schema does not change |
| Writes | `brain/writes.py` | reuse unchanged | Reached only through `proposals` (contract `brain-writes`) |

### 3.3 `proposals/`

| Part | Path | Label | What, or why new |
|---|---|---|---|
| Owner's path | `proposals/owner.py:566` `say_facts`, `:499` `say_none`, `:350` `undo_change`, `:519` `undo_none`, `:656` `read_changes` | reuse unchanged | v2 writes only here for what the owner said; `read_changes` gives the rows the reply is grounded on |
| Suggest | `proposals/suggest.py:261` `suggest` | reuse unchanged | Reached only through `inferred.py` |
| Review | `proposals/review.py:430` `approve` | reuse unchanged | Called by `onboarding/confirm.py` (D5) exactly as the review screen calls it; no `via` parameter is added: the chat origin is recorded by a separate audit event (§6.3) |
| Reads | `proposals/reads.py:120` `read_waiting`, `:90` `conflicts_of` | reuse unchanged | The pending suggestions and conflicts as coverage reads them |
| Reads: pending list | `proposals/reads.py` (new function `read_pending`) | new | `read_waiting` returns kind, entry and fields only. Rule C and the open-items block need the suggestion's id, source name and its stated fields in one bounded read. It lives in `reads.py` because that file imports neither `owner` nor `review` (its docstring, `:1-16`) |
| Rules | `proposals/rules.py:189` `foresee` | reuse unchanged | Rule C re-reads what an approval would write now |

### 3.4 Other modules and the web

| Part | Path | Label | What, or why new |
|---|---|---|---|
| The receptionist's loop | `receptionist/loop.py:468` `converse`, `:402` `_assistant`, `:416` `_run_tools` | reuse as a pattern; **extend** only under OD-5 | `converse` is receptionist-only (outcome claims, `correction`, the conversation lock, `tools.execute`). What is generic is the assistant-message rule (thinking blocks first, a blank text block dropped) and the per-reply cap on tool calls (`MAX_TOOL_CALLS_PER_REPLY = 3`, `:106`). Under OD-5 those two move to `llm/` and `converse` calls them with no change of behaviour (its cassettes and eval unchanged); otherwise `onboarding/agent.py` carries its own copy |
| LLM runner | `llm/runner.py:163` `CallRunner`, `llm/budget.py:147` `request_reservation_usd`, `llm/bounds.py:38` `input_token_bound`, `llm/port.py:118` `LLMRequest` | reuse unchanged | Every v2 call goes through them. A bigger request reserves more (§9) |
| Spend | `llm/spend.py:35` `spent_since` | reuse unchanged | The cap counts purposes. v2 keeps the purpose `interview_ask` for its reply calls, so `INTERVIEW_PURPOSES` (`onboarding/interview.py:159`) needs no change and cannot be forgotten |
| Turn runner | `core/turns.py:34` `MAX_RUNNING_TURNS`, `:54` `TurnRunner` | reuse unchanged | One v2 turn is one slot, under the same 90 s |
| Source checks | `sources/verify.py:203` `numbers_shown`, `:229` `name_shown`; `sources/numbers.py:136` `structured_digits_shown` | reuse unchanged | Rule C asks the same question of the reply's text that the quote check asks of a page |
| Source search | `sources/` (a read function over `documents`) | new (step 2, §8) | The only reads of `documents` text are the extraction worker's (`sources/extract.py:126`, `sources/website_job.py:81`), as the job principal. No read in a user's session exists |
| Audit | `audit/service.py:47` `AuditAction` | extend | One new action, `onboarding.confirmed`. The database checks only the format `noun.verb` (`supabase/migrations/20261129165422_audit_events.sql:62-64`): no migration |
| Settings | `core/settings.py:125` | extend | `setup_agent_v2: bool = False` beside `setup_daily_cap_usd` |
| Web | `apps/web/src/components/setup-screen.tsx`, `setup-chapter-parts.tsx`, `setup-panel.tsx`, `apps/web/src/setup/{state,view,chapters,actions,panels,load}.ts` | extend `setup-screen.tsx` and `view.ts` (a reply with no question; the header under O1); reuse unchanged the rest | Field by field in step 2 (§12). `setup/view.ts:100-110` `questionOf` already shows a reply that has text and no `asked` |
| Tests that exist | `tests/tenant-isolation/test_isolation_matrix.py:1108-1113` (`ONBOARDING`, `SOURCES`), `tests/e2e/setup*.spec.ts` | extend | Step 2 |

## 4. Decisions D1 to D7

Each is **confirmed**, **changed** or **rejected**, with reasons and the code that shows it.

### 4.1 D1 Memory: recent turns plus code-built open items — **confirmed, with two changes**

**What it is.** The model sees (a) the last K exchanges and (b) a short block of open items that code builds from rows. Both are rebuilt every turn, fenced as
data, and never evidence (§6.1). No new table, no stored summary.

**K and its bound (changed from "K = 8" to a number with a size bound).**
- K = **8 exchanges**: an exchange is the owner's message and its ending (a reply, or a failure). The longest reference in T229's twelve scripts is five turns
  (`same-as-women-minus-50` at turn 7 needs the 120 of `first-prices` at turn 2: `packages/eval-datasets/conversation.he.yaml:702`, `:731-735`);
  `resolved-price` is three. Eight leaves margin.
- Total **6,000 characters**, newest first; the owner's text is clipped to 600 characters and a reply to 400, each clip marked, and older exchanges are dropped whole, never
  summarised. Why a bound: an owner message may be 2,000 characters (`onboarding/messages.py:54`) and a reply 1,000 (`onboarding/said.py:74`), so eight raw exchanges could
  be 24,000 characters, and the budget reserves the request's UTF-8 bytes as input (`llm/bounds.py:38`; Hebrew is two bytes a letter). 6,000 characters is at most about 12,000
  bytes, which reserves about 0.0012 USD of input at Haiku's standard rate (0.10 USD per million, `llm/budget.py:67`).
- A failed turn's owner text is included and marked "not processed": the owner said it, and nothing was recorded.
- Read by a new bounded `messages.read_recent` (the last K turns by `turn`), next to `read_rows` (`onboarding/messages.py:187`), which reads every row of the business every turn today.

**The open-items block (changed: only what rows can say).** The audit listed "hedged and dropped answers"; code cannot build that: `Plan.hedged` is a counter
(`onboarding/said.py:357`) that `_Done` (`onboarding/interview.py:298`) and `Ending` (`onboarding/messages.py:522`) never store. So the block holds:

| Item | Source row | Function |
|---|---|---|
| Requirements put off and passed (ids) | `onboarding_sessions.skipped`, `.passed` | `onboarding/sessions.py:163` `get_session` |
| The waiting suggestions: kind, key, stated fields, source name, at most 10 | `proposals` (status `proposed`) | new `proposals/reads.py` `read_pending` |
| The conflicts: kind, what about, the field names, never a value | `proposals` | `proposals/reads.py:120` `read_waiting` → `Conflict` (`:63`) |
| How many critical requirements are still missing | coverage | `brain/coverage.py:143` `missing_critical` |
| What the previous turn did: its `asked`, its `fallback`, how many facts it refused | `onboarding_messages` | the rows `read_recent` returns |

Hedged and deferred answers live only in the recent turns' text, so they are forgotten past K turns. **Owner decision OD-3:** a migration (a small column per turn, for
example `onboarding_messages.hedged smallint`, and selective replay of the owner text of turns that had one) would keep them. Not needed for T229's targets (the longest gap is five turns); build
it only if the conversation eval shows retention lost beyond K.

**Why no table or summary.** (1) A model-written summary is model output about what the owner said; "500, not sure" summarised as "straightening: 500" would re-enter as a fact, so
it would need the extraction's checks all over again. (2) A table needs a migration, RLS and a tenant-isolation entry, and could drift from the rows it summarises; the rows are the
truth and are already stored. (3) Eight raw exchanges cover every reference T229 measured. **Revisit** if the conversation eval's retention stays under 95 % with references past K.

### 4.2 D2 Acknowledgement grounded in rows — **confirmed, with a structure**

Today the ask call is told three counts (`onboarding/prompts.py:542` `Recorded`) and may not speak of what was recorded at all (`ASK_RULES` rule 2, `:279-`; refused by `claims_a_record`,
`onboarding/said.py:495`). The reason is real: the recording run of 2026-12-05 claimed rows the database did not hold (`onboarding/interview.py:30-33`). v2 keeps the reason and drops the ban.

- **The reply is given rows, not counts.** For this turn code reads each change with `proposals/owner.py:656` `read_changes` (kind, `after` fields, the owner's quote, `undone`), each none
  with `brain/nones.py:136` `read_nones`, each suggestion created with `read_pending`, and a confirmation if there was one. Each becomes one line with an alias (`r1`, `r2`, ...): ids
  never reach a prompt (`onboarding/prompts.py:20-24`).
- **The reply names what it speaks of.** The new `Reply` has `acknowledges: [alias]`. Code refuses the reply (fallback `ungrounded`) when: an alias is not one of this turn's; a claim word
  (`CLAIMS`, `_PASSIVE_CLAIM`, `onboarding/said.py:160-161`) appears and `acknowledges` has no recorded or none line; or any amount, time, duration or phone-like number in the text is in
  none of: this turn's recorded lines, the Brain render, the open items, the owner's messages in the window. The last is new (the number allow-list); it also guards D4's answers.
- A line that is only a waiting suggestion may be spoken of as waiting ("מחכה לאישור"), never with a record verb.
- **What was not recorded.** Today it is not told, because telling made the model ask the owner to repeat (`onboarding/prompts.py:542-548`, eval of 2026-12-06). v2 tells the counts of
  hedged and refused facts, with a prompt rule "never ask to repeat" and an eval case for it. The pill (`RecordedChange`, `onboarding/messages.py:83`) is still the authority.

### 4.3 D3 Candidates across all groups, and declines — **confirmed, with three additions**

**The list.** `status.candidates_of` (`onboarding/status.py:95-130`) keeps the coverage's candidates that the chapter asks, at most `MAX_CANDIDATES = 3` (`:84`). The coverage's own
`candidates` (`brain/coverage.py:349-354`) are every requirement whose status is `missing` and not blocked, in every group, ranked by the group just talked about, critical first,
catalog order, put-off last (`:339-347`). v2's list (O1 yes) is that list minus what the interview never asks (`status._asks`, `:87`), minus `passed` and `skipped`, capped at six
for the prompt. With a website or files, the hold-back that T224 moved into the chapter order (ADR-025 T224 amendment 1) returns to the ranking: requirements with
`source_usually_answers` go after the rest. Under O1 = no the chapter filter stays and the cap lifts to the whole chapter (§4.6).

**How code still refuses a re-ask, across all groups.**
1. Answered, none and waiting requirements are not `missing`, so they are not in the list (`brain/coverage.py:11-31`).
2. `passed` and `skipped` are excluded from the list.
3. The list is computed after this turn's write (`onboarding/interview.py:491`, `_asking` runs after `_write`), so what the owner just said is already out.
4. `asks` must be a listed id or `none`; anything else is refused `off_list` (`onboarding/said.py:482`). `asks: id` needs exactly one question mark (`:514`); `asks: none` needs none (new): without that
   a no-question turn would be a way to ask something unlisted.
5. A requirement asked in the last two replies and still missing goes behind the others for three turns (the cooldown; **added**). It is derived from the stored `asked` of the last rows, no storage, and it may come
   back when nothing else is left. This is what T229's metric (b) needs: `location.phone` asked eight times in a row because it stayed first (baseline §1, §2). The audit's D3 did not cover it.

**What code does not catch:** a re-ask written as an instruction without a question mark ("ספרו לי מה המחיר"). Code cannot read Hebrew intent. It is measured by the conversation eval (it must
count asks from the text, not only the declared `asks`, which is what T229's metric (a) reads), not claimed as enforced.

**How a decline or a deferral is kept (answer: no `brain_nones` write, no new column, nothing to migrate).** The extract output gains `set_aside: [{requirement, quote, why}]`, `why` being `declined` or
`later`. Code keeps one only when `requirement` is a catalog id the interview asks, its status now is `missing`, and `is_verbatim(quote, turn.text)` (`onboarding/said.py:214`). The hedge check does not apply:
a hedge ("אצטרך לבדוק") is how owners defer. In the write transaction (T5): `declined` of an optional (`useful`) requirement is written to `onboarding_sessions.passed` by the new
`sessions.pass_requirement` (audit `onboarding.passed`, `AuditAction` at `audit/service.py:89`); `declined` of a critical one, and every `later`, to `skipped` by `sessions.skip` (`onboarding/sessions.py:428`, audit
`onboarding.skipped`). Both columns exist (`supabase/migrations/20261205200608_onboarding.sql:118`, `20261210120000_onboarding_chapters.sql:38`), with checks that accept any catalog id.
Why not a none: a none says "the business has no email" (`brain/nones.py:1-28`), and nones count as done for readiness (`brain/coverage.py:91` `DONE`); a decline says "do not ask", the value stays missing and a critical one stays
on the publish warning. Hours, policies and prices cannot have a none at all (`brain/nones.py:68-80`). A wrong `set_aside` only silences a question and writes no Brain row; the owner reopens it with
"להשלמה" (`onboarding/sessions.py:298-299`). v1 honours both columns, so rollback is safe (§4.7). The audit row cannot tell the button from the chat; a `via` code in the payload is a one-line option.

### 4.4 D4 Owner questions answered from the Brain — **confirmed, with a finding**

Today nothing answers: extract rule 7 gives a question no facts (`onboarding/prompts.py:276`), and ask rules 1 and 2 turn every reply into the next question (`:279-`). T229: 0 of 21.
- **Finding.** `<brain>` is already in every ask request, whole (`onboarding/prompts.py:415` `render_brain`, `:583` `ask_request`). The common answer needs no tool; the audit's "Brain read tool" is needed
  only if the render must be cut for size. Step 2 (§8) decides whether such a tool exists; the leaning is none until the render is cut.
- **What code enforces:** the number allow-list (D2): an amount that is in neither the Brain nor a row is refused. **What the prompt and the eval enforce, not code:** "not known yet" when the Brain lacks it; no advice on
  prices (`ASK_RULES` rule 7, `:313`); wording as a statement about the Brain ("לפי מה שיש עכשיו במוח העסקי...") and never a promise of what the receptionist will do.
- A message that is both a fact and a question ("ושישי? סוגרים ב-2, ומה היא תגיד על חניה?") is both: T3 and T5 write the fact, the reply answers.

### 4.5 D5 Confirmation evidence — **changed: narrowed, and decided by code**

The audit: "כן" to a value the agent proposed approves that suggestion through `review.py` as the owner's act. **Kept:** the path (`proposals/review.py:430` `approve`), the need for a security review.
**Changed:**
1. It is **not the owner-stated tier**. The Brain row keeps the suggestion's own source (`interview`, `website` or `file`: `review.py:466`, `as_suggested`), and the approval is an owner's decision recorded as
   `decided_by`. This is ADR-010's tier 2 ("a member approves") with a new channel, not a widening of tier 1: `owner.say_facts`, `Source.OWNER` and ADR-025 decision 5 are untouched. (An earlier plan to note a widening
   in ADR-010 and ADR-025 is dropped; step 3's notes say so.)
2. **The yes is decided by code from the owner's own message**, never by the model, a tool result or a stored text.
3. **Narrow kinds**: a service's price or duration, a day's hours, the salon's phone. Free text (a policy statement, an FAQ, a description) stays on the review screen.
4. **It writes nothing the reply did not show**: the reply's text must show every number of the row that would be written and no other number.

The rule, with every element and every unhappy path, is §6.3. It is the riskiest idea in the design; the security reviewer reads §6.3 first.

### 4.6 D6 Chapters as progress only — **Owner decision O1; both answers specified**

The 2026-12-09 decision made chapters a stored, owner-moved gate (`docs/plan/setup-ux-plan.md`, "Owner decisions" 3). Where the gate sits in code: `candidates_of` returns `[]` outside an asking chapter and
keeps only the chapter's requirements (`onboarding/status.py:109-125`); a chapter with nothing left makes no ask call and replies `chapter_done` (`onboarding/interview.py:161`, `:606-609`); the open question and the
end card follow it (`onboarding/question.py:203`, `apps/web/src/setup/view.ts:107`).

| | **O1 = yes: progress display only** | **O1 = no: keep the gate** |
|---|---|---|
| Candidates | Every askable requirement, ranked (§4.3); no chapter filter | The chapter's askable requirements; cap lifted from 3 to the whole chapter |
| `chapter_done` stop | Never produced: the agent keeps talking | Kept |
| The stored chapter, `move_chapter`, "ממשיכים", "לפרק הקודם", `passing` | Unchanged and still the owner's actions; the server no longer lets them limit what the agent asks. Whether "ממשיכים" stays a visible button and what the header shows is a screen question (§12) | Unchanged |
| `has_sources` order | Returns to the ranking | Stays in the chapter order |
| Memory, grounded acknowledgement, owner questions, declines, no-question turns, confirmations (D1 to D5) | All delivered | All delivered: none of them needs a cross-chapter question |
| Rollback to v1 | Safe: v1 reads the same stored chapter and treats it as a pointer | Safe |

**What O1 changes for T229.** By this reading of the 17 failed checks (`docs/plan/setup-agent-v2-baseline.md` §2) none depends on the gate: the owner-question, memory, correction, deferral and decline
failures are fixed inside a chapter (D1 to D5), and `deposit-amount-asked` is a catalog row. O1 is a product choice (free movement, no forced stop), not a condition of closing the gap. Step 3 maps each
check and marks any that turns out to depend on it. **No build row assumes O1.**

### 4.7 D7 The flag — **confirmed**

- **Name and place:** the environment variable `SETUP_AGENT_V2`, the setting `setup_agent_v2: bool = False` in `core/settings.py` next to `setup_daily_cap_usd` (`:125`), and a commented line in `.env.example` beside `SETUP_DAILY_CAP_USD`.
- **Scope:** the whole API process, so every business that process serves. It is read once, when the turn is claimed (`onboarding/router.py:262-271`, where the cap is read today), and passed to the turn: a turn in flight finishes on the
  path it began.
  **Owner decision OD-4:** a per-business flag needs a column or a table (a migration). Not needed for the owner's own trial (one local environment); a pilot with several salons may want it.
- **Default off.** `make start` does not turn it on; the owner's trial is `SETUP_AGENT_V2=1 make start`. CI and `make e2e` run with it off until a v2 row adds its own spec with it on.
- **Rollback:** unset it and restart. Both paths use the same tables. What v2 wrote is read correctly by v1: `passed` and `skipped` (`onboarding/status.py:112-124`), approved suggestions (they are Brain rows),
  and replies with text and no `asked` (`onboarding/question.py:173-175` falls back to the first candidate). v1 is removed only by a later row after the owner's yes.

### 4.8 What the audit got wrong or left out

| Audit claim | Re-checked | Consequence |
|---|---|---|
| D1: the open items hold "hedged and dropped answers" | Not derivable: `Plan.hedged` is never stored (`onboarding/said.py:357`; `onboarding/interview.py:298`; `onboarding/messages.py:522`) | §4.1: the block holds what rows say; OD-3 |
| §3 row 14: a "Brain read tool" | `<brain>` is already whole in every request (`onboarding/prompts.py:583`) | §4.4: no tool until the render is cut |
| D3: code never re-asks an answered, none or passed requirement, and a decline is "not stored" | The first is true. A decline has a place (`skipped`, `passed`) but no chat writer | §4.3 |
| D1 to D7 cover T229's gaps | Metric (b), the unanswered re-ask (57 %), is covered by none: the answer is the cooldown, not memory | §4.3 item 5 |
| D5: "approve through `review.py` as the owner's act" | True as a path; the audit did not say where the target comes from or what the reply must show | §6.3 |
| §3 row 18: `salon_catalog()` "called directly in 8 files" | 7 callers in `apps/api/src` (`snapshots/service.py:452`, `onboarding/{interview.py:535, sessions.py:76, question.py:138, prompts.py:573, chapters.py:106, status.py:91}`), plus the definition (`brain/catalog.py:391`), 2 scripts, 7 test files | §5 lists them |
| §6 T4: "new prompts `interview-ask-v9`/`extract-v7`" | `Asked` requires `asks` to be a candidate (`onboarding/prompts.py:183`); a no-question reply, `acknowledges` and `confirms` are a new output model | `interview-reply-v1`, v1's prompts untouched |
| Overview §5(a) step 5: "the top three candidates of the session's state" (`docs/architecture/overview.md:137`) | Stale since T224: the chapter, not the state. Not edited here (`docs/architecture/**` is out of scope) | Reported |

## 5. The engine and the domain configuration

**The requirement** (owner requirement 2): the generic engine owns conversation, context, planning, tools, evidence handling and safety. A domain configuration defines a business type's concepts, requirements,
relationships and discovery guidance (terminology, examples, source guidance, readiness criteria). Extend the existing template and catalog; no parallel plugin system. Moving salon words into a config
file is not the goal: the engine must have no salon branch, and a second vertical must be added by data and domain code, not by changing orchestration.

### 5.1 What exists today

- **The template is data**: `packages/domain-schemas/salon-template.json` (`vertical: "salon"`, `version: 1`, 6 groups, 34 requirements: 17 critical, 17 useful, 31 asked in discovery and 3 in settings),
  validated by `brain/catalog.py:298` `Catalog` (its JSON Schema is generated, `:405` `main`). One requirement has `tier`, `group`, `state`, `depends_on`, `applies_if`, `satisfied_by`,
  `source_usually_answers`, `hint`, `why` (web text keys) and `panel` (`brain/catalog.py:228`).
- **Two closed enums are code on purpose** (ADR-025 decision 1, "a new kind of condition is a line of code"): `Check` (`brain/catalog.py:85`, eight values, each naming a salon kind: `HAS_SERVICE`, `EVERY_SERVICE_PRICED`, ...) and
  `Predicate` (`:119`). Their meaning is `brain/coverage.py:242` `_check_status` and `:265` `_applies`; the publish gates read the same enum in `snapshots/gates.py:123` `CHECK_READS`.
- **One catalog, hard-coded**: `salon_catalog()` (`brain/catalog.py:391`, `functools.cache`, the path at `:59`). Callers in `apps/api/src`: `snapshots/service.py:452`; `onboarding/interview.py:535`, `sessions.py:76`, `:225`,
  `question.py:138`, `:225`, `prompts.py:573`, `chapters.py:106`, `status.py:91`, `:111`, `:213`. Outside it: `scripts/conversation_evals.py:295`, `:300`, `scripts/document_evals.py:990`; tests `apps/api/tests/test_{publish_gates,onboarding_panels,brain_catalog,onboarding_candidates,interview_said,brain_coverage,onboarding_chapters}.py`, `tests/integration/test_interview.py`.
- **No vertical key on a business.** `businesses.category` has a check of five salon values (`supabase/migrations/20261128190330_businesses.sql:28-30`; `identity/businesses.py:41`). There is no `vertical` column.

### 5.2 Which part is which

| Part | Where today | Belongs to | v2 |
|---|---|---|---|
| The turn lifecycle: claim, lock, deadline, endings, retries, the cap | `onboarding/messages.py`, `onboarding/interview.py`, `core/turns.py`, `llm/spend.py` | Engine | Unchanged |
| Context building: recent turns, open items, recorded rows | new (§4.1, §4.2) | Engine | Reads rows through the catalog and coverage only; no requirement id and no salon word in it |
| Planning: coverage, candidate ranking, cooldown | `brain/coverage.py`, `onboarding/status.py` | Engine (the catalog is its input) | Extended (§4.3) |
| Evidence: verbatim quote, hedge, digits, said or inferred, none, rule C | `onboarding/said.py`, `sources/numbers.py` | Engine, with a **language layer** (Hebrew hedge words `HEDGES` `:77`, duration words `:122`, claim words `:147`) | Unchanged; the language layer is per language, not per vertical |
| Guards, streaming, fallbacks | `onboarding/said.py`, `onboarding/interview.py:226` | Engine | Extended (§4.2, §4.3) |
| Loop and tools | `receptionist/loop.py` (pattern), new `onboarding/agent.py` | Engine | New, no vertical branch |
| Concepts: the Brain's kinds and tables | `brain/models.py:53` `EntryKind`, `brain/service.py` `TABLES`, snapshot schemas | **Domain, in code and SQL** | A second vertical needs typed tables and a snapshot schema: a migration (ADR-025 admits it). Not data-driven; stays (step 2 §13) |
| Requirements, tiers, dependencies, applicability, readiness | `packages/domain-schemas/salon-template.json`, `brain/catalog.py` | **Domain, data** | Unchanged format, plus the fields below |
| What a requirement is called to the model (an English line) | `onboarding/prompts.py:362` `TOPICS` (a dict of requirement ids in code) | **Domain, misplaced in code** | Moves into the template as `requirements[].topic` |
| The vertical's noun and discovery guidance in the prompts ("a hair and beauty salon") | `onboarding/prompts.py:218`, `:279`; `onboarding/preferences.py:248`; `sources/prompts.py:164`, `:194` | **Domain, misplaced in code** | A `discovery` block in the template: `business_noun`, short per-group guidance. The v2 prompts take them from the template; v1 and the preferences and sources prompts keep theirs until a later row |
| Which group an entry kind belongs to | `onboarding/interview.py:431` `GROUP_OF` | **Domain, misplaced in code** | `kind_group` in the template |
| Chapters as a display | `onboarding/chapters.py:50` `CHAPTER_GROUPS` (twin `apps/web/src/setup/chapters.ts`) | Domain (display grouping) | A `progress` list in the template; both twins read it (their test compares against the catalog today) |
| What the model may extract: kinds and fields | `onboarding/prompts.py:82` `KindName`, `FieldName`; `onboarding/said.py:188` `_KEYS`, `:273` `_value` | **Domain, in code** | Stays: the extract schema is the Brain's. A second vertical writes its own (§13) |
| Per-field number rules: price, times, duration, phone | `sources/numbers.py:136` `structured_digits_shown` | Domain, in code, keyed by field name | Stays; rule C's eligible kinds are exactly the fields it can check |
| The phone "none" rule | `onboarding/said.py:417` | Domain and language | Stays |
| Publish gates | `snapshots/gates.py:123`, `snapshots/document.py:345` | Domain, in code | Stays |
| Texts of each requirement: hint, why, panel labels | `apps/web/messages/he.json`, `en.json` (`Catalog.*`) | Domain, data | Unchanged |
| Source reading rules | `sources/prompts.py:164` | Domain wording in an engine prompt | Later row; not v2 |
| Eval sets | `packages/eval-datasets/{interview,conversation,...}.he.yaml` | Domain | A vertical brings its own |

### 5.3 The extension, and what it is not

The template gains optional data and one loader; the engine reads the domain only through them.
1. `requirements[].topic`: the English line (today `TOPICS`). `discovery.business_noun` and `discovery.guidance`: short text the v2 prompts include. `kind_group` and `progress`: replace `GROUP_OF` and `CHAPTER_GROUPS`. All
   are fields of the existing `Requirement` and `Catalog` models (`brain/catalog.py:228`, `:298`), checked when the file loads, with the generated schema re-rendered (`:405`).
2. `catalog_for(vertical)` beside `salon_catalog()`, and the callers in `onboarding/` take the catalog as an argument or read it once per turn instead of importing the salon one. The key comes from the business:
   today only `category`, so the mapping from `category` to a template is a table in code; a second vertical changes the category check (a migration). That is a step 2 finding (§13), not a v2 row.
3. **A rule for the build:** the v2 engine files (`onboarding/agent.py`, `confirm.py`, the context and tool code, the v2 prompts' fixed rules) contain no requirement id, no `EntryKind` value and no vertical word. A test greps for them.
4. **Not built:** a plugin registry, a loader of Python from the template, an expression language, a generic relation model (service to staff stays as free text, `brain/models.py:367`; typed relations are the audit's "not now"),
   a second template, or any change to the Brain's tables.

The paper test (a property-management company: its tables, requirements, `Check` lines, terminology, panels, source guidance, eval set, and the file-by-file proof that no orchestration changes) is step 2, §13.

## 6. The trust boundary, unchanged

### 6.1 Item by item (owner requirement 1)

| Item | How v2 keeps it | Proof in code |
|---|---|---|
| **Verbatim-quote said or inferred** | The one function that decides what the owner said takes this turn's message and the Brain, and nothing else: `plan(extraction, owner_text, brain)`. v2 does not change its signature or body, and passes it `turn.text`, never a window. Its quote check is a substring test of the quote in that one message (`is_verbatim`) | `onboarding/said.py:364`, `:214`, `:320`, `:233`. A test (a build row) feeds a quote that is only in a recent turn: it must come out inferred, never said |
| **Provenance** | Every write still leaves a `proposals` row with its `source`, the owner's words (`quote`) and, for a decision, `decided_by`. D5's approval keeps the suggestion's source and quote and adds `decided_by` | `proposals/owner.py:147` `_record`; `proposals/review.py:763` `_record_approved` ("Never source, suggested, the quote or the key") |
| **Suggestions and approval** | The reply loop and the read tools have no write path. `inferred.py` still cannot reach the owner's path. The only new code that reaches `proposals.review` is `onboarding/confirm.py`, called from T5. Build rows add `confirm.py`'s neighbours (the tools, the context code) to the `source_modules` of `owner-path` so they cannot import `owner`, `review` or `brain.writes` | `pyproject.toml:374` `owner-path`, `:363` `brain-writes`, `:223` `module-onboarding` |
| **Undo** | Said facts and nones keep their undo (`undo_change`, `undo_none`). An approval has none by design ("approvals and rejections have no undo", `proposals/review.py:29`); a wrong confirmation is fixed by saying the right value (an undoable owner change). A put-off or passed requirement is reopened with "להשלמה" | `proposals/owner.py:350`, `:519`; `onboarding/sessions.py:298-299` |
| **`brain_nones`** | Written only by `say_none` for a none the owner said, quote verified. A decline is never a none (§4.3). `takes_the_none_back` is unchanged | `proposals/owner.py:499`; `onboarding/said.py:417`; `brain/nones.py:68-80` |
| **RLS and tenant isolation** | Every read and write runs in the owner's own session (`scope()`), never a service role. The no-migration path adds no table. Every new read (`read_recent`, `read_pending`, the tools) takes the caller's session and the business id from the verified claim. Each new route, table or tool gets an entry in `tests/tenant-isolation/test_isolation_matrix.py` (tools: step 2) | `onboarding/interview.py:349`; `.claude/rules/api.md`; `tests/tenant-isolation/test_isolation_matrix.py:1108` |
| **Idempotent turns** | The claim is unchanged: one `message_key` per business, a retry returns the stored turn and does not run the model again. The confirmation runs only inside T5, while the turn is open; a second approval is `ProposalDecided`, caught, a no-op | `onboarding/messages.py:455`, `:490-497`; `onboarding/interview.py:374-375`; `proposals/review.py:107` |
| **The interview lock** | T5 takes it first (`messages.lock`), then reads the rows, then writes; the ending takes it again. The confirmation is written inside T5, so inside the lock, and takes the Brain write lock (`approve` begins with `begin_write`) after it, the same order as `say_facts` | `onboarding/interview.py:372`; `onboarding/messages.py:175`, `:538`; `proposals/review.py:430` |
| **Safe persistence** | What is stored is what is true: the write commits before the reply is asked for; a reply that is refused, fails or times out ends the turn `replied` with a `fallback` code and no text; a failure before the write ends it `turn_failed` with a code; an exception's text is never stored; the write is never cut by the deadline | `onboarding/interview.py:24-28`, `:589-591`, `:605-622`, `:413` `_write_whole` |

### 6.2 Recent turns, open items, tool results and excerpts are never evidence

The model sees these as fenced data, and nothing it writes about them can write a fact. Code enforces it in four places:
1. **By signature.** The only evidence functions are `said.plan`, `said.set_aside` and rule C; each takes this turn's message (`turn.text`). None takes a context block, a stored turn or a tool result. A quote is never matched against a
   block.
2. **By the write path.** The extract output is the only thing T5 writes from, and `plan` checks it (above). The reply call and the tools have no write path: they return text, and a tool is read-only (§8).
3. **By the yes.** Rule C reads the owner's message only (§6.3, element 3). A "כן" in a recent turn, a suggestion's quote, a document excerpt or the agent's own earlier reply is not a yes.
4. **By fencing.** Every block is data with `<` escaped (`onboarding/prompts.py:383` `escape`) and the data rule (`:212` `_DATA_RULE`) extended to `<recent_turns>`, `<open_items>`, `<recorded>` and tool results. Source text is escaped the same way (§8).

**One residual risk, same class as today's, to be reviewed.** `plan` lets the owner's digits be in the quote while the entry's name comes from context: "130" after "כמה עולה תספורת?" names the haircut by the question
(`onboarding/said.py:11-17`). With eight turns of context the model can attribute "זה 550" to a service named three turns ago. The value is still the owner's own digits and the echo with undo shows which entry took it, but a
wrong attribution is possible. Mitigations: the extract prompt says a fact whose entry is not named in this message and not certain gets an empty quote (which makes it a suggestion: `onboarding/prompts.py:233` rule 3 already allows it); an eval case
with two services and an ambiguous "זה" expects a clarifying question, not a write; and the extract prompt tells the model the window is for resolving references and never a source of facts (a hedge from an earlier turn must not come back as a
suggestion; an eval case measures it).

### 6.3 D5's confirmation rule ("rule C")

A separate, named rule in its own file (`onboarding/confirm.py`), so that it can be reviewed alone. **Rule C: a bare "yes" from the owner approves exactly one open suggestion when the previous reply showed that suggestion's value and nothing else.**

**1. Target.** An open suggestion (`proposals` status `proposed`, source other than `owner`: `proposals/review.py:347` `_open_one`) of an eligible kind: a service's price or duration, a day's hours, the salon's phone. `foresee(known, suggested)`
(`proposals/rules.py:189`) must give a whole entry (`result` not None); free-text fields (policy statement, FAQ, description, notes) are not eligible. A suggestion that would replace a value the Brain has is eligible only when the
reply showed the old value too (element 2, the old value being allowed).

**2. What the previous stored reply must have shown.** The reply R is the last row of the previous turn, a `reply` with text (not a fallback), and the turn right before the owner's message. All of the following hold, tested against the *stored* `R.body`
by code, not by the model:
- `R.asked` is the requirement the suggestion answers, and that requirement's status now is `waiting` (a suggestion exists for it; `brain/coverage.py:180-239`). A reply that merely mentions a price while asking something else has another `asked`.
- The would-be-written row `now.result = foresee(...).result` has every digit-bearing value in `R.body`: `sources/verify.py:203` `numbers_shown(fields, body)`, the same function that checks a page's quote; and its name or key: `:229` `name_shown` for a service,
  and the weekday word for hours (a small table of Hebrew weekday names, new).
- **No other number**: every number in `R.body` is a value of `now.result` or of the entry it replaces. New check, the reverse direction of `numbers_shown` (which only requires a superset). This is what stops "באתר 120, אצלכם 130?" from approving 120.
- `R.body` holds exactly one question mark (`onboarding/said.py:514`).
- Exactly one eligible suggestion satisfies all of the above. Zero or two or more: no approval.
The same predicate runs when the reply is made (T9): a reply that sets `confirms` is refused (`confirm_unshown`, `confirm_ambiguous`) unless it passes.

**3. Which words count as a yes.** The owner's whole message, after `onboarding/said.py:199` `normal` and with punctuation, emoji and spaces removed, equals one entry of a closed list of a few words ("כן", "כן בבקשה", "נכון", "בדיוק", "yes" and
their plain variants). The list is Hebrew content: **O4**, a draft for the owner. Anything else is not a yes: a longer message, "כן אבל", "כן, ובשישי 16" (a mixed message is an ordinary turn; the suggestion stays waiting), "לא", "אולי". A "no" approves nothing and
rejects nothing (rejecting on a "לא" is a non-goal for v2).

**4. Written by which function.** `onboarding/confirm.py` `apply`, called from T5 inside the turn's one write transaction, under the interview lock and only while the turn is open. It calls `proposals/review.py:430` `approve(session, business_id, proposal_id, seen=<now.entry.updated_at>)`,
unchanged. The Brain row's source is the suggestion's, never `owner` (`:466`). Role: owner or administrator (`begin_write`); a viewer cannot claim a turn at all (`onboarding/router.py:279` `_claim` requires `WRITERS`).

**5. What the rows record.** `proposals`: status `approved`, `decided_by` = the owner, `decided_at`, `before`, `after`; `source`, `suggested` and `quote` untouched. Audit: `proposal.approved` (payload `kind`, `source`, `edited: false`, `changed`) and a new `onboarding.confirmed`
(payload: the turn number and the proposal id; ids and numbers only: `.claude/rules/database.md`, audit payload rule). The new action needs no migration (§3.4). The turn's ending lists nothing for it under **Option 1**.
**Owner decision OD-2:** with **Option 2**, one migration adds two nullable columns to `onboarding_messages`: `confirms uuid` (the reply stores which suggestion it asked about, so `asked` is no longer how the target is found) and `confirmed_ids uuid[]` (the yes-turn lists what it approved, so the echo can show it
as it shows `change_ids`). Recommendation: Option 1 first, because rule C fails closed (an ambiguity writes nothing); take Option 2 if the security review finds the derivation too clever or the eval shows many refused confirmations. It needs a `db-migration` row and a
tenant-isolation check.

**6. Unhappy paths.**

| Case | What code does |
|---|---|
| The value changed or was undone since it was shown | T2 re-reads under the lock and re-runs element 2 against `now.result`, the row the approval would write now. A changed entry gives a row with a number the reply did not show: no approval. `approve`'s own `seen` check (`ProposalChanged`) is a second stop. A suggestion decided or superseded meanwhile: `ProposalDecided`, caught: no write |
| Two values shown | The reply is refused when made (`confirm_ambiguous`). If one is stored anyway, element 2 finds two matches or one match with a foreign number: no approval |
| An ambiguous yes ("כן אבל", a yes with another fact, "אוקיי נראה") | Not in the closed list: an ordinary turn, the suggestion stays waiting |
| "כן" inside an excerpt | A yes is read from `turn.text` only. A website page, a document excerpt, a suggestion's quote, a tool result or the agent's own reply holding "כן" is data. Test: the owner asks "מה כתוב באתר על שישי?", the excerpt contains "כן", nothing is approved |
| A viewer | Cannot claim a turn (`_claim`); `approve` also refuses (`begin_write`: `forbidden`) |
| A retried `message_key` | `begin_turn` returns the stored turn and the model and rule C do not run again (`onboarding/messages.py:490-497`). A second bare "כן" with a new key: R is now the confirmation's own reply, whose `asked` is not a waiting requirement: no target, an ordinary turn |
| The turn was closed meanwhile (`interrupted`) | `_write` finds the turn not open and raises `TurnClosed` before writing (`onboarding/interview.py:374-375`) |
| A "yes" to an ordinary question | R's `asked` is not the waiting requirement, or R shows no suggestion's value: no target. ("יש לכם מקדמה?" "כן" never approves a price.) |
| A suggestion's source text tries to steer | The target is chosen by code from rows and the stored reply, never from model output or source text; the model only words the question, and its text is checked before it is stored |

**7. The two T229 checks that need it, handled by confirmation and never by the digits rule.**
- `thursday-early`: "ביום חמישי אנחנו סוגרים מוקדם, ב-17" states closing at 17; the model fills the opening time (09:00) from the Brain, and the digits rule (`onboarding/said.py:320`) refuses to call it said because 09:00 is not in the quote. It does not matter whether the fact ends as a suggestion or is
  refused: the baseline does not record which (`docs/plan/setup-agent-v2-baseline.md` §3), and a build row's first test pins it. Under D5 the suggestion (if there is one) is shown ("ביום חמישי פתוחים 9:00-17:00, נכון?"), and a bare "כן" approves it.
- `same-as-women-minus-50`: 70 is the model's arithmetic, not the owner's digits (it becomes a suggestion, baseline §3). The reply shows "תספורת גברים 70 ₪, נכון?" and a bare "כן" approves it.
- The digits rule, `plan` and `numbers.structured_digits_shown` are not touched. **Eval consequence:** both checks expect an `owner` row (`packages/eval-datasets/conversation.he.yaml:221-224`, `:731-734`); after D5 the row is an approved suggestion whose source is `interview`. The check is re-scoped in
  step 2 to "an approved row with the value, after a scripted yes", written down, not loosened.

---

## 7. T229 map — *step 3*
## 8. Read tools — *step 2*
## 9. Limits and cost — *step 2*
## 10. Persistence, recovery, rollback — *step 2*
## 11. Evaluation plan — *step 2*
## 12. Frontend and API contracts — *step 2*
## 13. Paper test: property management — *step 2*
## 14. Hebrew example conversations — *step 3*
## 15. ADR-035, amendments, non-goals — *step 3*
## 16. Build rows and questions for the owner — *step 3*
