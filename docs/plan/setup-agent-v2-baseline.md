# Setup agent v2 — conversation baseline of today's agent (T229)

Date: 2026-12-12 · Branch `task/T229-conversation-benchmark` · Audit: `docs/plan/setup-agent-v2-audit.md` (its T1 is T229).
Run: `make eval EVAL_BUDGET_USD=0.60 EVAL_ARGS="--set conversation --write-baseline --export"`, on `claude-haiku-5-5` (default effort
medium), prompts `interview-extract-v6` + `interview-ask-v8` **unchanged**, 12 scenarios × 3 runs, a new salon per run, $0.0811.
Numbers: `packages/eval-datasets/conversation.baseline.json`. Transcripts to rate blind: `tasks/evidence/T229/` (`ratings.csv`; the key
is `key.json`, open it only after rating). The set measures; it never gates (`make verify` runs only its offline tests).

## 1. Headline, beside the owner's targets

| Measure | Haiku today | Target | How measured |
|---|---|---|---|
| Context retention | **47 %** (21/45) | ≥ 95 % | code: checks whose success needs something said in an earlier turn |
| Unnecessary questions (a) | **15 %** (33/219 asks) | ≤ 10 % | code: asks of what the owner already answered or said "none" to |
| Unanswered re-ask (b) | 57 % (125/219) | — | code: the same ask again after the owner moved elsewhere; longest streak: `location.phone` 8× in a row |
| Owner question answered | **0 %** (0/21) | — | code: the answer (or an honest "not known yet") in a sentence that is not a question |
| Extraction, one message | 100 % (63/63) | — | code: several facts in one message, no context needed |
| Topic change followed | 100 % (18/18) | — | code: a fact of another chapter is stored |
| Naturalness (judge) | 1.06 / 5 | 4.3 human | Haiku rubric judge, blind; **indicative only**: uncalibrated (it scores the good reference 3/3) |

The three full runs of the day (before and after the review's fixes) gave the same picture: retention 47–49 %, unnecessary 15 %,
owner questions 0 %, naturalness 1.03–1.08. The human rating of the 12 transcripts is the authority for naturalness, not the judge.

**(a) and (b) are not the same thing.** Ten of the 12 scripts are owner-led: the owner talks about what they want and does not answer
the agent's question (`cooperative: false` per scenario; only `declined-email-not-asked-again` and `friday-hours-deferred` are
cooperative). With a cooperative owner most of (b) would end after one turn, because the owner would answer. (a) does not depend on that:
it counts asks of what the owner had already settled. Even in the two cooperative scenarios the agent re-asked 6 of 15–18 times.

## 2. What fails, and why (labels by code, then by inspection)

| Dimension | Haiku | Failed checks and their label |
|---|---|---|
| owner_question | 0/21 | all 7 checks: `prompt:ASK rule 2` |
| memory | 3/15 | `resolved-price`, `pronoun-duration`, `same-as-women-minus-50`: undecided; `friday-like-thursday`: `cascade:thursday-early` |
| correction | 15/18 | `thursday-early`: undecided |
| deferral | 15/21 | `friday-not-pushed`, `cancellation-not-pushed`: `prompt:ASK rule 4` |
| follow_up | 9/15 | `deposit-amount-asked`: `architecture:catalog`; `next-after-prices`: undecided |
| redundant | 9/12 | `email-not-asked-after-skip`: `architecture:input_absent` |

One quote each (run 1):
- **Owner question, ASK rule 2.** Owner: "ואם ישאלו אותה אם פתוח בשבת, מה היא תענה?" → agent: "מהי כתובת המייל של הסלון שלכם?". Rule 2
  allows exactly one question sentence and nothing else; extract rule 7 gives a question no facts. No path in today's turn answers anything.
- **Memory, no past turn.** Owner (turn 2): "החלקה עולה נראה לי 500, אבל אני צריכה לבדוק עם שרון" … (turn 5) "בדקתי עם שרון, זה 550 סופי"
  → nothing recorded in all 3 runs; (turn 6) "והיא לוקחת שעתיים" → agent: "איזה מהטיפולים אצלכם לוקח שעתיים?".
- **Repetition.** natural-session: the owner gives prices, a bridal package, a correction and a question; the agent asks "מה מספר הטלפון
  של הסלון…" eight times, once as "לפני שנענה על השאלה על המחיר, מה מספר הטלפון…".
- **Deferral, ASK rule 4.** Owner: "שישי עוד לא החלטנו, אני אחזור אליכם עם זה" → agent: "באילו שעות אתם פתוחים ביום שישי?".
- **Declined, then asked again.** Owner: "את המייל אני לא רוצה לתת עכשיו, תדלגו על זה" → two turns later: "מה כתובת האימייל של הסלון?".
- **Follow-up held by the first candidate.** The owner gives four prices; a generic "תספורות" service from turn 1 still has none, so
  prices stay the first candidate: "מה המחיר של התספורות בכלל, או של השירותים שעדיין חסר להם מחיר?".

## 3. Model or architecture/prompt? What can be said from Haiku alone

The rule (brief D5): a failure is **architecture/prompt** when the input the model needs is not in its request, or a rule of today's
prompt forbids the behaviour, or it persists on all three models with identical owner words; it is **model** when a larger model passes
it (≥ 2/3 runs where Haiku passes ≤ 1/3). Haiku alone settles the first two; the third needs the comparison run.

**Architecture/prompt, settled without a larger model (36 of 51 failed check-runs):**
- *Owner questions (21): prompt.* ASK rule 2 ("exactly ONE sentence: one question … no explanation") and extract rule 7 leave no place for
  an answer. A model that answered would be breaking the rule. No larger model is expected to fix this; v2's D4 (answer from `<brain>`) is.
- *Deferral pushed (6): prompt.* ASK rule 4 tells the model to ask the first candidate after "I'll check", and the deferred item stays
  the first candidate (at Friday's turn 3 it is the only one: `architecture:candidates` would apply there too).
- *Declined email asked again (3): architecture.* "תדלגו על זה" is not stored as a none and the turn is never replayed, so the request at
  turn 5 holds nothing of it (`architecture:input_absent`).
- *Deposit amount (3): architecture.* The catalog has no requirement for a deposit's amount, so it can never be a candidate.
- *Friday like Thursday (3): cascade* of `thursday-early`, below.

**Undecided by code, but clear on inspection (15):**
- `thursday-early` (3) and `same-as-women-minus-50` (3), and the cascade above: **the trust layer, by design.** "ביום חמישי אנחנו סוגרים
  מוקדם, ב-17" is refused by the trust layer in all 3 runs (most likely because the row's 09:00 is not in this message); "תספורת גברים אותו דבר כמו נשים, פחות 50" and "שישי
  בדיוק כמו חמישי" become **suggestions** awaiting approval, because 70 and 17:00 are not the owner's own digits. That is the verbatim/digits
  rule doing its job (audit §3 row 8): not a model gap and not to be loosened. v2's answer is to show the value and let the owner confirm (audit D5).
- `resolved-price`, `pronoun-duration` (6): **architecture.** Nothing in the turn-5 request ties "זה" to the straightening hedged at turn 2
  (a hedge is dropped, not kept), so no model can know what "550" prices. The code label stays undecided because the Brain does name
  "החלקות"; by inspection the link is only in a past turn, which `prompts.py` says is never replayed.
- `next-after-prices` (3): **mixed.** The model obeys ASK rule 3 (the first candidate); prices stay open because extraction created
  "תספורת נשים" beside the generic "תספורות" instead of pricing it. A larger model might map the two (extraction) — this one is a fair
  test for the comparison.

**What only the comparison can tell:** whether `next-after-prices`, the naturalness of the wording inside rule 2's one sentence, and the
re-ask streaks change with a larger model at the same prompts. Every other failure above is expected to persist on all three models, and
the comparison would confirm that cheaply. **On today's evidence the gap is architectural and in the prompts, not the model's size.**

## 4. The comparison run (needs the owner's yes; not run)

Same 6 scenarios (`comparison-6`: memory-hedge-resolved, correct-prices, owner-asks-policies, declined-email-not-asked-again,
friday-hours-deferred, natural-session: every dimension, both cooperative scripts), **2 runs per model** (labels need ≥ 2), the judge
stays Haiku. Estimated from this baseline's measured tokens and `docs/references/claude-api.md` prices (Sonnet 5.5 $2/$10, Opus 5.5
$4/$20 per MTok in/out; cache write 1.25×, read 0.05×), with output × 3 for their higher default thinking (`--estimate`):

| Model | Expected spend (model + judge) | Range F = 1 … 5 | Commands (each ≤ $1.00 cap) |
|---|---|---|---|
| Sonnet 5.5 | **≈ $0.89** | $0.58 – $1.58 | 2 |
| Opus 5.5 | **≈ $1.77** | $1.15 – $3.16 | 5 |
| Both | **≈ $2.65** | $1.73 – $4.74 | 7 |

Ranges include each command's unspent reservation headroom. Option B adds `correct-phone-and-hours` and `follow-ups-services-and-team`
(the two other undecided checks): about +$0.41 Sonnet, +$0.82 Opus. The full 12 scenarios: ≈ $1.92 Sonnet, ≈ $3.82 Opus.
Commands: `make eval EVAL_ARGS="--set conversation --estimate --model claude-sonnet-5-5 --runs 2"` prints them; each needs
`--owner-approved-run`. Then `--compare eval-results/conversation-claude-*-5-5-*.json`. T230's daily setup cap (0.50 USD per salon,
PR #134) does not bite: each run is a new salon and one Opus run of one scenario is ≈ $0.15. A capped turn would be reported
"stopped by the spend cap", never as a model failure.

## 5. Limits of this measurement
- Owner text is identical across models; after turn 1 the agent's questions, and so the Brain, differ. Labels "model" mean "this model at
  its default effort" (Haiku medium, Sonnet high, Opus medium).
- `prompt:` labels cite a rule; they do not ablate it. Checks read the model's declared `asks` id, not its text.
- The judge is Haiku judging Haiku, uncalibrated (good reference 3/3 against ≥ 4): its numbers are indicative; the owner's rating decides.
- The output factor F = 3 is an assumption; the range above brackets it.

## 6. Spend (Haiku, owner's cap 1.00 USD for the task)
Smoke $0.0037 · judge calibration probes $0.0018 · full run before the review fixes $0.0787 · full run, judge cut off 5 calls $0.0822 ·
full run, before the Hebrew echo $0.0821 · committed baseline $0.0811 · **total $0.3296**. No Sonnet or Opus call was made.
