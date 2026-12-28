# ADR-025: Requirement catalog over the typed Brain; coverage is computed

## Status

Accepted, 5 December 2026 (approved with the T203 brief, decisions 1 to 10; Phase 2 plan D1, D6; schema retro P1
option C). Builds on ADR-004 and ADR-010 (what the owner says is trusted on entry), ADR-022 (the Brain tables, keys that
start with `business_id`) and ADR-024 (the owner's path, `interview` suggestions, the `owner-path` contract). Makes the
one exception to overview invariant 5 (decision 4). Dated notes in ADR-010 and ADR-024 point here.
Amended 9 December 2026 (T223, owner decision 4 of the setup UX plan) and 10 December 2026 (T224): the two
"Amendment" sections below; decisions 1 and 2 are not edited.

T307, 10 December 2026: the publish gates use the catalog. A critical fact the owner said there is none of (decision 4's
`brain_nones`) passes the `critical_facts` gate and is listed apart on the publish screen ("אמרתם שאין"); this is the
"T307 decides what a critical none means" of the revisit list. A conflict blocks only when it is about a critical fact
(the `critical_conflicts` gate); the handoff rules are the `handoff` gate's alone, and a none does not satisfy it.
After T301 (ADR-030) the `handoff` gate reads the typed configuration: handing over on, and a typed rule that hands over or
the owner's words (the catalog's `preferences.handoff_rules` stays a critical requirement of readiness, not of the facts gate).

T231, 12 December 2026 (ADR-035, proposed; takes effect only when the owner approves the design, and only with `SETUP_AGENT_V2` on): **decision 6** changes. A turn is one extract call and one reply call (`interview-reply-v1`) with the write between them; the reply may carry no question; a reply that claims a record is allowed when this turn's rows back it; the candidates are not cut to the top three (across groups only if O1 is yes); what the screen says was recorded still comes from the rows. **Decision 2's ranking** gains a pause of three turns for a question the owner left unanswered, and `skipped` and `passed` may now be written from the chat (the requirement set, `coverage()` and readiness are unchanged). **Decision 5** (said or inferred) and decisions 1, 3 and 4 are unchanged. **The T224 amendment:** if the owner answers O1 yes, the chapter is a progress display, `candidates_of` keeps no chapter filter and `chapter_done` is not produced; if no, it stands, with the cap of three lifted to the chapter. Decisions 1 and 2 and the amendments are not edited.

## Context

The setup agent must know what it still has to ask, say why, never ask again what is known or what the owner said
there is none of, and tell the owner how ready the Brain is (SA-2, SA-5, 12.4). The Brain is typed tables where `null`
means "not known" (ADR-022), so "asked, the owner said there is none" has no place in it, and snapshot v1 must not
change (retro P1). The interview also turns the owner's Hebrew into facts: a misread sentence that takes the owner's
path becomes trusted (ADR-010's own risk).

## Decision

1. **The catalog is data.** `packages/domain-schemas/salon-template.json` (`vertical`, `version`, `groups`,
   `requirements`), checked when it loads by the models in `brain/catalog.py` (its JSON Schema is generated from them).
   One requirement: `id` · `tier` (`critical`, `useful`) · `group` (a category of the readiness meter) · `state` (the
   onboarding step that asks it) · `depends_on` · `applies_if` (a named predicate from a closed list, or
   `field == value` on a one-row entry; no expression language) · `satisfied_by` (one field of a one-row entry, or a
   check from the closed list `Check`, some with an argument: a weekday, a policy topic) · `source_usually_answers` ·
   `hint` and `why` (text keys in the web app's messages). A refused template names the requirement: unknown field,
   check or predicate, unknown group or dependency, a `depends_on` cycle, a text key missing in a locale. A new kind of
   condition or check is a line of code, never a vertical branch. The catalog is read only and never reaches a snapshot.
2. **`coverage()` is pure and never stored** (`brain/coverage.py`; no SQL, no clock). Inputs: the Brain, the nones,
   the open suggestions (mapped by the caller: `brain` may not import `proposals`), the catalog, and from a session the
   skipped ids, whether the owner has a source, and the groups the last answer touched. Per requirement, the first
   that holds: `not_applicable` (a dependency does not apply, or `applies_if` is false), then `answered`, `none`,
   `waiting` (an open suggestion would answer it) or `missing`. A value always beats a none. "Every entry has X" is
   about each entry, and with no entry it is `missing`, never true of nothing. A `missing` one whose dependency is not
   done is hidden: counted, `blocked_by` set, never a candidate. Candidates: `missing` and not hidden, ranked by the
   group just talked about, then the rest, then what a source usually answers (when the owner has one), then the
   skipped; within each, critical first, then catalog order. It lives in `brain`, so `onboarding` now and `snapshots`
   (the T307 gate) can both read it.
3. **Readiness** is answered or none over the requirements that apply, also per group; the percent is rounded down and
   has no threshold. The publish warning lists `missing_critical` (missing or waiting) and, apart, `critical_by_none`
   ("you said there is none"); the owner may publish anyway. The gate that blocks is T307's.
4. **"The owner said none" is `brain_nones`**, a tenant table owned by `brain`, outside the snapshot (the receptionist
   still says she does not know). A row names a field of a one-row entry, a whole section of a list, or a field of
   every entry or of one entry (`entry_id`, no foreign key), with the owner's quote, who and when; one per target.
   A weekday (open or closed), a policy (a statement, "אין מקדמה") and a price (an amount or "on consultation") are
   values, so they never have a none; the table's checks refuse the price. It is written and taken back only through
   `proposals/owner.py` (`say_none`, `undo_none`) into `brain/writes.py`: owner or administrator, the Brain's write
   lock, a cleaned quote, refused when the Brain already has the value, `brain_none.recorded` and `.undone` audit
   events with codes and ids only. Undo deletes the row (SELECT, INSERT, DELETE; no UPDATE). **It leaves no
   `proposals` row**: a none is not an entry, and `proposals` checks name the Brain's kinds and their before and after.
   This is the one exception to invariant 5.
5. **Said or inferred.** An interview fact takes the owner's path (`owner`, approved, an undo) only when it validates
   and its quote is found verbatim in this turn's owner message: NFC, invisible marks removed, white space collapsed,
   at least 2 characters, and every number it states shown in the quote (the price; the hours of opening, closing
   and breaks; a duration in digits or a fixed word such as "חצי שעה"; the phone's digits); a closed day needs a
   closing word ("סגור"). No word of doubt may stand in its sentence or in the next short clause before or after it;
   when the quote is not verbatim the whole message is read for doubt. "בערך" before a duration is not doubt, before
   a price it is. A field code cannot read is left out and counted, and the rest of the fact stands.
   `proposals.owner.say_facts` finds the entry by match key, writes only the stated fields, keeps the quote on the
   `proposals` row, and makes each entry one change (the weekdays of one turn are one). Any other fact becomes an
   `interview` suggestion from `onboarding/inferred.py`, with the owner's whole message as its quote; that file is in
   the `owner-path` contract. A hedged fact is dropped, never a suggestion; a none that is not said is dropped (there is no suggested none).
6. **A turn makes two model calls, none inside a transaction:** `interview-extract` (structured), code validates and
   writes in one transaction, coverage again, code takes the top three candidates of the session's state, then
   `interview-ask` (streamed) picks one and words it. A pick outside the candidates counts as the first. What the
   screen says was recorded comes from the rows; the "why" is the catalog's text. A question that claims a record,
   asks two things or nothing is replaced by the catalog's hint (`fallback`) and never fails a turn whose answer is in.

## Amendment, 9 December 2026 (T223)

Setup now opens on the owner's website and files, so the onboarding steps are `created → sources → discovery →
review → ready` and `preferences` is no longer a state (`FIRST` is `sources`). Three rules change; the rest of the
decisions above stand.

1. **`state` may be `settings`** (decision 1): the three `preferences.*` requirements are filled on the receptionist
   settings screen and never asked by the setup agent. They still count in coverage and in the publish warning
   (which lists them apart, linked to the settings screen), but `candidates_of` never picks them, so no step asks them.
   `AskedIn` is `discovery` or `settings`; the load-time check is `{AskedIn} - {SETTINGS} <= {OnboardingState}`.
2. **One writer of "the owner has a source"** (decision 2): the session's `has_sources` is written only by the sources
   step's action (`POST .../onboarding/session/sources`, owner or administrator, from `sources` only, one transaction
   with the move to `discovery`). The turn no longer reads it from a message: `interview-extract-v6` has no `sources`
   field and `interview-ask-v7` has no preferences step. `setup.sources` is no longer a requirement or a question.
3. **The migration writes audit rows itself.** Moving existing sessions (`preferences → review`, an untouched
   `discovery → sources`) is SQL as `postgres`, with no `auth.uid()` and no membership, which `audit.record()` needs.
   It inserts `record`'s five columns directly (`onboarding.state_moved`, actor null, payload `{from, to, migration:
   true}`), commented in the file as the one exception to "audit only through `record()`" (`.claude/rules/database.md`).

Consequence: an old session that was in `preferences` lands in `review`; one in `discovery` with turns, or in the old
`sources`, keeps its `has_sources` (possibly unknown) and its state.

## Amendment, 10 December 2026 (T224)

The setup runs in chapters (`business`, `hours`, `services`, `policies`, then `later`, `review`, `ready`), stored on the
session (`chapter`, and `passed`, the useful questions the owner let go with "ממשיכים"). One rule of decision 2 changes
shape; its content stands.

1. **The rank of a candidate is the chapter's order.** `candidates_of` keeps only the requirements of the session's
   chapter (in `later`: the put-off ones, in chapter order; never a passed one) and ranks them by today's rule inside it:
   the group just talked about, then critical first, then catalog order. A requirement the owner asked to complete
   ("להשלמה") is first while the chapter is that one: the last `onboarding.state_moved` event says which (an audit
   read, no column). What a source usually answers is no longer a rank: with a website or files the chapters
   themselves go in the order business → policies → hours → services, which is the same "held back while a source is
   read" the decision meant, now visible to the owner as the order of the chapters.
2. **A chapter with nothing left makes no ask call** (the reply is stored with `fallback: chapter_done`, no text); the
   screen shows its end card from the stored chapter.

The model still never moves the chapter and never passes a requirement: both are the owner's action, audited.

## Amendment, 14 December 2026 (T237, Setup Agent v2, flag on only)

The owner's 2026-12-12 answer (O1, `docs/plan/setup-agent-v2-design.md` section 4.6): the chapters stay on the screen, the
server no longer holds the agent to them. With `SETUP_AGENT_V2=1` the two rules of the 10 December amendment change; with the
flag off they stand as written, and `candidates_of` is untouched.

1. **The rank is still coverage's, but the chapter is a preference, not a filter** (`status.rank_v2`): the requirement a move
   opened, then the groups the owner just talked about from any chapter, then this chapter's, then at most three from other
   asking chapters (critical first, catalog order). Never a passed one, one the interview never asks or a blocked one; a
   put-off one only in `later`. Code still decides what may be asked (`off_list` stays the policy check).
2. **A chapter with nothing left makes a reply call.** The reply answers and says what was recorded, asks nothing (`asks`
   must be `none`), and the end card shows under it, with the message box. A chapter that never asks (sources, review,
   ready) still makes no call (`fallback: chapter_done`). The stored chapter, `move_chapter` and "ממשיכים" are unchanged and
   stay the owner's actions; `status_of` stays chapter-based.

## Amendment, 28 December 2026 (T236, Setup Agent v2, flag on only)

Decision 5 for hours. The quote rule is unchanged: every time the owner's own change states must be shown in the quote.

1. A change of part of a day (an opening time, a closing time or both ends of a break) is the owner's own change. The other
   values of that day are the Brain's row, read under the write lock. No row, a closed day, or a merged day that is not valid:
   refused and counted.
2. A digit-bearing value the model copied from the Brain (equal to the row's, absent from the quote) is taken out before the
   rule is applied. This only removes.
3. "Like another day" is never the owner's own change: the model names two weekdays, code copies the Brain's day into an
   `interview` suggestion. The model never gives the time. Only the copied day needs a row, and it is not copied when
   something said of it in that message was not recorded.

## Consequences

Good: one function answers "what is missing" for the meter, the next question and the publish warning, so they cannot
disagree; nothing stored goes stale when a fact is edited or undone; a catalog change needs no data migration; the
snapshot and the receptionist are untouched; an inferred fact cannot become trusted by import contract and by check.

Bad: a none's history is its audit events only, with no before and after; a catalog change silently moves every
business's readiness (its version is not recorded with anything); the API reads the template from the repository, so
a deploy (Phase 4) must ship it; the closed lists mean a second vertical may need code lines; a verbatim quote proves
the words were said, not that the model read them right ("כן" is verbatim): the echo and the undo are the defence;
a paraphrase the owner meant waits in "מוח עסקי" as a suggestion; coverage runs on every read (cheap at salon size).

## Alternatives considered

- **Store readiness or coverage on the session.** A second truth that every Brain save and undo must update.
- **Coverage in `onboarding`.** `snapshots` may not import it, and T307's gate needs it.
- **An expression language for conditions.** A parser and a second place for logic; two predicates serve the salon.
- **Retro P1 option A (ask again), B (a none marker on every column and in the snapshot) or D (a none the
  receptionist says).** A annoys the owner; B and D need snapshot v2. D can be built on this table later.
- **A none as a `proposals` row.** Its checks and before/after describe Brain entries; a none would fake one.
- **Every interview fact on the owner's path (ADR-010 as first read).** Turns a misreading into a trusted fact.
- **One model call per turn.** The candidates depend on what the answer just recorded, so it could ask it again.

## Revisit when

A second vertical template is written; T307 decides what a critical none means for the gate; customers are hurt by
"I don't know" where the answer is "no" (option D, for named fields); T212's eval report shows said facts sent to
suggestions or misread facts recorded at a rate the owner does not accept.
