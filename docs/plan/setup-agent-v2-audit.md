# Setup Agent v2 — Phase 0 audit (no implementation)

Date: 2026-12-12 · main at `d3d414a4` · Scope: the brief `setup-agent-v2-claude-code-plan.md` (owner, §20 "Phase 0 only").
Method: the orchestrator read the interview turn, prompts, candidate selection, chapters and the receptionist's tool loop;
three read-only agents audited (a) Brain, proposals, catalog, sources, `LLMPort`, tenancy, (b) the setup screen and its API
contract, (c) ADRs, plans, board, tests and evals. Key claims were re-checked by grep (end of §6). Nothing in the code was changed.
No tests or evals were run for this audit; test behaviour below is read from code and test names.
Task numbers: the audit's T1 is board task **T229** (conversation benchmark), its T3 is **T230** (setup spend cap); T2 and T4–T9 get board numbers when planned.

## 1. Verdict in five lines

1. The rigidity is real and it is **designed in**, in three places: the ask prompt (one sentence, one question, no acknowledgement),
   the candidate gate (top 3 of the current chapter only), and the memory model ("No past turn is replayed: the Brain is the memory").
2. The **trust layer is strong and should stay unchanged**: verbatim-quote said/inferred, hedges, nones, suggestions, undo, quote
   verification of sources, guarded fetch, RLS, idempotent turns, stream guards.
3. **LangGraph is not justified now.** The rigidity is in prompts and gating, not in the orchestration runtime. The receptionist already
   runs a bounded, streamed tool loop in plain code (`receptionist/loop.py`). ADR-007's revisit trigger has not been met.
4. "Vertical-agnostic" is **partly true**: the catalog format is data, but the Brain tables, `Check`/`Predicate` enums, prompts and
   `salon_catalog()` calls are salon-shaped. That is acceptable for v2. A second vertical is a separate, later project.
5. No eval measures naturalness, multi-turn context or adaptivity. Per the owner's own 2026-11-29 note ("build adaptive selection only
   if evals show a gap"), **the first task is to measure the gap**, then fix it.

## 2. Current state: what a turn does today

```mermaid
flowchart LR
  O[Owner message] --> C[begin_turn: claim + lock<br/>messages.py]
  C --> R1[read Brain, nones,<br/>open question]
  R1 --> X[LLM 1: interview-extract-v6<br/>Brain + last question + THIS message only]
  X --> P[said.py plan: verbatim quote?<br/>digits shown? hedged?]
  P --> W[ONE write tx: owner.say_facts / say_none<br/>else suggest_inferred]
  W --> CV[coverage + candidates_of:<br/>top 3 of CURRENT CHAPTER]
  CV -->|none left| END[fallback chapter_done<br/>end card, owner presses ממשיכים]
  CV --> A[LLM 2: interview-ask-v8 streamed<br/>exactly one sentence, one question]
  A --> G{guards: claims a record?<br/>2 questions? off-list?}
  G -->|refused| FB[catalog hint shown instead]
  G --> S[stored reply + panel]
```

Files: `onboarding/interview.py` (turn), `prompts.py` (EXTRACT_RULES, ASK_RULES), `said.py` / `inferred.py` (trust),
`status.py:95 candidates_of`, `chapters.py`, `question.py`, `messages.py`; `brain/catalog.py` + `packages/domain-schemas/salon-template.json`;
`brain/coverage.py`; `proposals/owner.py`, `suggest.py`; web `components/setup-screen.tsx`, `setup/*.ts`.

## 3. Capability-by-capability assessment

Assessment key: **OK** = correct, keep · **Partial** · **Insufficient** · **Missing** · **Unclear**.

| # | Capability (brief §) | Current implementation (evidence) | Assessment | Specific gap | Recommendation |
|---|---|---|---|---|---|
| 1 | Natural replies: acknowledge, explain, transition (§4.2, §11) | `ASK_RULES` rule 2: "exactly ONE sentence … never with תודה … No acknowledgement, no summary … no explanation" (`prompts.py`) | **Insufficient** (deliberate) | The prompt forbids what the brief wants. The rule exists because the model once claimed records the rows did not hold (T203 recording 2026-12-05) | **Replace** the rule, keep the reason: no claim of saving unless code supplies it (§5 D2) |
| 2 | Answer the owner's questions (§4.1) | EXTRACT rule 7: a question gives empty lists. ASK rule 1: on an instruction "do not discuss it: ask your question". No path answers anything | **Missing** | Owner asks "what will the receptionist say about X?" and gets the next question | **Add** a grounded answer from the Brain (read only) |
| 3 | Multi-turn memory / reference resolution (§4.1, §9) | `prompts.py` docstring: "No past turn is replayed: the Brain is the memory". Extract sees only `<last_question>` + this message | **Missing** | "Like I said about Dana" cannot resolve. Hedged answers are dropped and forgotten | **Add** recent turns from `onboarding_messages` (already stored) + a code-built context block. No new table at first |
| 4 | Multi-fact answers, out of order (§4.1) | Extract handles many facts of any group. Facts outside the chapter are written (`touched()` → follow-up ranking) | **OK** | Only follow-up within the chapter is asked | Retain |
| 5 | Agent chooses next action (§4.3) | `candidates_of` gives at most 3 of the session's chapter. Model must pick one ("off_list" → first). No candidate → no model text at all (`CHAPTER_DONE`) | **Insufficient** | Model cannot defer, explore, confirm, or stay silent. Chapter end is a hard stop | **Extend**: widen candidates to all askable requirements, ranked by coverage; allow "no question" turns |
| 6 | Chapters as presentation, not reasoning (§5.4) | Chapter stored on `onboarding_sessions`, owner moves it (`may_move`). `question.py` returns no question outside the chapter. Web header "פרק N מתוך 7", end cards, clean chat per chapter | **Insufficient** for v2, but **owner-decided** on 2026-12-09 (`docs/plan/setup-ux-plan.md` §"Owner decisions") | Decoupling reverses part of that decision | **Owner decision O1** (§7) |
| 7 | Requirement catalog + computed coverage (§5.4) | ADR-025; 34 requirements, tiers, `depends_on`, `applies_if`, statuses answered/none/waiting/missing/n.a.; pure, tested (`test_brain_coverage.py`) | **OK** | — | **Retain unchanged**. It becomes the agent's planning input and the readiness gate |
| 8 | Trust boundary: model proposes, code decides (§5.3) | `said.py` (verbatim quote, digits, hedge), `owner.say_facts`, `suggest.py`, `brain_nones`, undo per change, import contracts `brain-writes`/`owner-path` (pyproject) | **OK** (strong) | — | **Retain unchanged**. All v2 writes go through these |
| 9 | Provenance to a turn / source row (§5.3) | `proposals` has `source`, `source_name`, `source_place` (text), `quote`. No `turn_id`/`message_id`, no FK to `knowledge_sources`. Turn ↔ change link exists the other way: `onboarding_messages` stores `change_ids` | **Partial** | Fact → source row is text only. Fact → turn is recoverable through the message | Retain. Add an FK only if the design needs it (likely not for v2) |
| 10 | Multi-turn evidence (fact stated across turns) | Quote must be verbatim in THIS turn's message | **Insufficient** for "yes, that one" answers | A confirmation answer ("כן") cannot be owner-stated. It becomes a suggestion | **Design** an explicit rule: a confirmation of a value code showed. Never weaken the verbatim rule |
| 11 | Conflicts (§10) | T209: computed, never stored (`proposals/reads.py:90`); publish gate `critical_conflicts` | **OK** for sources vs Brain | No owner-vs-earlier-owner contradiction flag: `say_facts` overwrites (undoable) | Retain. Consider a "you said X earlier" confirm later |
| 12 | Source intelligence at conversation time (§10) | Docs/websites stored in `documents`. Extraction job → verified suggestions. **No search/excerpt function, no route to page text** (grep: no tsvector/ILIKE/trigram). ADR-009 defers retrieval | **Missing** (read side). **OK** (ingest, SSRF `core/fetch.py`, quote verify `sources/verify.py`) | Agent cannot "look before asking" | **Add** one business-scoped, bounded read tool over `documents` (late in v2) |
| 13 | Tools / bounded loop (§6.4, §7.2) | `LLMPort` supports strict tools, streaming, thinking blocks. `receptionist/loop.py`: `MAX_MODEL_CALLS=4`, `MAX_TOOL_CALLS_PER_REPLY=3`, short tx per tool, "no success without a row" claim check, streamed guards | **OK** as a pattern. **Missing** for setup | Loop is receptionist-specific | **Extend**: extract a shared bounded loop. Do not add a framework |
| 14 | Budgets (§6.4, §16) | `llm/budget.py` reservation budget, **per process** ($1 default). WhatsApp has a per-business daily cap (`channels/turn.py:162`). Setup: none. `BEFORE_PILOT.md` lists it | **Insufficient** | One salon can spend without limit in setup | **Add** a per-business daily cap for setup (reuse the channels pattern). Needed before pilot anyway |
| 15 | Turn safety: idempotency, deadline, interrupt, concurrency | `message_key`, advisory lock, 90 s deadline, `interrupted` endings, runner caps 20/5 (`core/turns.py`), `test_interview.py` | **OK** | — | **Retain unchanged** |
| 16 | Tenant isolation (§16) | RLS + transaction auth context, job principal, `tests/tenant-isolation/*`. Statement timeout 3 s, so no LLM call inside a tx (already the pattern) | **OK** | Any new tool must use the same scope | Retain. Each new tool joins the isolation matrix |
| 17 | Readiness vs coverage (§12) | 5 publish gates (`snapshots/gates.py`): document, critical_facts, critical_conflicts, handoff, calendar | **Partial** | No consistency or quality check (e.g. a price with no duration is fine if not critical) | Extend later with one gate at a time. The framework already supports it |
| 18 | Vertical-agnostic engine (§8) | Template is data. But `Check`/`Predicate` closed enums, `coverage._check_status`, `CHECK_READS`, `publish_blockers`, `salon_catalog()` called directly in 8 files, "hair and beauty salon" in EXTRACT/ASK/preferences prompts, no `vertical` column | **Partial** | A second vertical needs new Brain tables + code checks (ADR-025 admits it) | **Extend** modestly in v2: domain wording out of the prompts, loader keyed by template. No second vertical now |
| 19 | Typed relationships, e.g. service → staff (§4.4) | None. `EmployeeData.specialties` is free text (`brain/models.py:367`) | **Missing** | Agent can't record "only Dana does colour" in a typed way | **Defer**: a Brain schema change tied to booking needs, not to the setup agent |
| 20 | Frontend streaming, retry, history, undo, panels | SSE relay, `message_key` retry, poll on broken stream, reload from API, echo with undo, catalog-bound panels (`setup-screen.tsx`, `chat/*`, `setup/*`) | **OK** | Panels are bound to the single `open_question` | **Retain**. Panels stay optional widgets |
| 21 | Evals of conversation quality (§15) | `interview.he.yaml` 55 cases, Haiku × 3, threshold 0.90, 10 safety cases 3/3. They measure extraction, safety, format ("one ?"), not re-asking | **Missing** for naturalness, context, adaptivity, owner questions | Nothing shows today's gap or would prove v2 better | **First task** (§6 T1) |
| 22 | LangGraph decision (§6) | ADR-007 "no framework … without a new ADR". Revisit when a flow "needs branching with checkpoints and resumption that plain code makes awkward". CLAUDE.md: not before Phase 4 | Trigger **not met** | — | §4 |

Note: the brief says the experience "has been experienced as rigid". The repo holds no such record (the only owner complaint is
2026-12-09: "a bit sloppy and hard to get through", a UX complaint that led to chapters). The owner's brief is now that record.

## 4. LangGraph: recommendation

**Do not adopt LangGraph for v2. Keep ADR-007 and record why in a new ADR.** A coded spike is not needed to decide this. The reasons
are in the code:

- **The rigidity is not an orchestration problem.** It comes from ASK rule 2, `candidates_of` (chapter-only, max 3), the `off_list`
  fallback and the no-history design. A graph would carry the same rules into nodes. This is the brief's own §13.5 warning: "moving it into a graph".
- **The hard parts already exist in plain code.** Bounded loop, tool calls in short transactions, claim-checking against rows, streaming
  guards, interrupt and idempotency (`receptionist/loop.py`, `interview.py`). LangGraph would wrap them, not replace them.
- **Each turn ends when the owner's message is answered.** Nothing waits mid-flow for a human (brief §6.3 agrees). State is
  already in Postgres (`onboarding_sessions`, `onboarding_messages`, proposals). A checkpointer would be a second store, with RLS
  and 3 s statement-timeout friction, plus a new dependency the agents must learn.
- **ADR-007's trigger is "a third flow needs hand-written checkpoint-and-resume".** None does.
- **The right reuse is to extract the receptionist's loop** into a small shared `bounded_tool_loop` (model calls ≤ N, tool calls ≤ M,
  deadline, budget, per-tool short tx, claim check), and use it for setup.

Revisit if v2 ever needs a suspended multi-step flow across owner turns (e.g. a long investigation with owner approvals in between).

## 5. Target shape (proposal, for the design task to confirm)

```mermaid
flowchart LR
  O[Owner message] --> C[claim + lock: unchanged]
  C --> X[extract: unchanged trust path<br/>+ recent turns as context]
  X --> W[write via said.py / owner / suggest: unchanged]
  W --> L[bounded loop, 1 call usually, max 3:<br/>context: recent turns, Brain, coverage TOP N across all groups,<br/>this turn's recorded rows, open items]
  L -.read tools.-> T[read_brain · pending suggestions/conflicts · search_sources]
  L --> R[reply: ack/answer + 0..1 question + optional panel]
  R --> G[guards: no record claim unless from rows,<br/>max one question, grounded answers]
  G --> S[stored reply]
```

Design decisions the design task must settle (with the owner where marked):

- **D1 Memory.** Last K turns (e.g. 8) from `onboarding_messages`, plus a code-built `<open_items>` block: hedged and dropped answers,
  skipped requirements, suggestions this session created. Rebuilt every turn, never evidence, no new table. Add a stored summary only if evals show K turns are not enough.
- **D2 Acknowledgement without false claims.** Code passes the turn's recorded rows (`change_ids` → values) to the reply call. The
  model may echo values that code shows it. A record-claim word with nothing recorded stays a refusal. The echo pill stays the authority.
- **D3 Candidates.** All askable requirements ranked by `coverage()` (follow-up, critical, catalog order). The model may pick any,
  or none (an ack-only turn). Code still never lets it re-ask an answered/none/passed requirement.
- **D4 Owner questions.** Answered from `<brain>` only. If unknown, say so. No advice on prices (existing rule 7).
- **D5 Confirmation evidence.** "כן" to an explicit value the agent proposed (from a suggestion or source) → approve that suggestion through
  `review.py` as the owner's act, with the turn recorded. This needs a security review (full track).
- **D6 Chapters (owner, O1).** Keep chapters as a progress display and the readiness grouping. Drop the server-side gate and the "ממשיכים" stop.
- **D7 Flag.** `SETUP_AGENT_V2` per environment. Old path untouched until evals and the owner's trial say v2 is better.

## 6. Revised task breakdown (replaces brief §14 for now)

Each row is one thing the owner can try, on this repo's tracks (`docs/process/workflow.md`). The brief's Phase 5–6 items for a second
vertical, relations and a real-owner pilot are deliberately not here.

| Task | Outcome the owner can try | Track / tags | Depends |
|---|---|---|---|
| **T1 Conversation benchmark** (board: **T229**) | `make eval EVAL_ARGS="--set conversation"`: ~12 scripted multi-turn owner scripts (reference to earlier turn, owner question, topic change, "I don't know", correction, multi-fact). Judged by code (re-asks, answered question, retained context) plus a transcript the owner reads. Run on today's agent = **baseline of the gap** | Full · `ai` | — |
| **T2 Design + ADR-035** | Spec of §5 with Hebrew example conversations for the owner. ADR-035: setup agent on a shared bounded loop, LangGraph not adopted, amends ADR-025 decision 6 and the T224 amendment. Reviewed by a separate reviewer | Full · `ai` (docs only) | T1 |
| **T3 Setup spend cap** (board: **T230**) | A salon that passes its daily setup cap gets a clear Hebrew message, no model call (channels pattern). Already a `BEFORE_PILOT` item | Fast · `paid`-adjacent | — (parallel) |
| **T4 Remembers and replies like a person** | Behind the flag: recent turns + open items (D1), acknowledgement from rows (D2), answers owner questions (D4), may skip asking. New prompts `interview-ask-v9`/`extract-v7`. T1 shows the gain, the 55 old cases still pass | Full · `ai` | T2 |
| **T5 Free to move between topics** | Candidates across groups (D3). Chapters become progress only (D6). Web header and end cards adapted. e2e updated | Full · `ai`,`ui` | T4, O1 |
| **T6 Shared bounded loop + read tools** | Receptionist loop extracted (no behaviour change, its evals green). Setup gets `read_pending_suggestions`/`conflicts`, so "the website says 120, is that right?" | Full · `ai`,`security` | T4 |
| **T7 Looks in your files before asking** | `search_sources` tool: business-scoped, bounded excerpt from `documents`, injection-wrapped. The agent confirms a value from a source (D5) | Full · `ai`,`security` | T6 |
| **T8 Domain wording out of the engine** | Salon text moved from EXTRACT/ASK/TOPICS into the template. Loader keyed by template id. Proof: a fake second template in a unit test, no orchestration change | Fast · `ai` | T5 |
| **T9 Flag flip** | Owner runs `make demo-brain FRESH=1` on v2, compares transcripts with v1, says yes. Old path removed in a later task | Owner demo | T4–T7 |

Not now, recorded for later: typed relations (service → staff), FK from proposals to sources, quality gates beyond the 5,
a stored conversation summary, a second vertical, LangGraph.

## 7. Owner decisions needed

- **O1** Chapters: keep them as progress only (no server gate, no forced "ממשיכים")? This reverses part of 2026-12-09 decision 3.
- **O2** Placement: v2 between Phase 3 and the pilot (recommended, §8), or now, pausing Phase 3?
- **O3** Model for the setup agent's reply call. Haiku is the rule for tests. Whether production setup needs a larger model is a T1/T4
  measurement, and a paid decision.
- **O4** Hebrew voice of the new agent (the T2 example conversations).

## 8. Unverified assumptions

- That K recent turns fit the cost and latency budget on Haiku (≈2 calls/turn today). T1/T4 measure it.
- That one reply call (not a loop) suffices for most turns. Tools are only needed for T6/T7.
- That the existing 55 interview cases need only re-scoping, not loosening, when ASK rule 2 changes. Checked: the runner counts the
  code fallbacks `no_question`, `off_list`, `two_questions`, `claims_a_record` (`scripts/interview_evals.py:100-103`), and a safety case fails on
  them. v2 allows turns with no question, so T4 must change that rule explicitly and in writing, never silently.
- All 55 baseline cases at 3/3 was not tallied by this audit.
- The frontend reported `partial` carries cumulative text. Whether several partials per turn arrive was not run.

## 9. Reusable as is

`said.py`, `inferred.py`, `owner.say_facts`/`say_none`/`undo_change`, `suggest.py`, `review.py`, `brain_nones`, `coverage()`, the catalog
and template, `messages.py` (claim, lock, endings, idempotency), `core/turns.py`, `LLMPort` (tools, stream, budget, cassettes), the
stream guards, `sources/verify.py`, `core/fetch.py`, publish gates, RLS scopes, the web SSE relay/retry/follow, the echo with undo, answer panels.

Grep checks run for this audit: no `eligib|service_employee|employee_ids` in src or migrations; no `tsvector|ilike|to_tsquery` in src or
migrations; no `vertical` column in migrations; `daily_cap` only in `channels/turn.py` and the sources upload cap.
