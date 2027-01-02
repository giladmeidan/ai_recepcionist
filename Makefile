# AI Business OS - developer entry points. Works with GNU Make 3.81 (macOS default).
# Run `make` or `make help` to list targets.

.DEFAULT_GOAL := help

UV_RUN := uv run --locked --all-packages
# pnpm 12 would otherwise install on its own and rewrite pnpm-lock.yaml when a manifest and the
# lockfile disagree; fail instead, like `uv run --locked` does.
PNPM := pnpm --config.verify-deps-before-run=error
PY_PATHS := apps/api/src apps/workers/src apps/api/tests apps/workers/tests packages/api-contracts/scripts packages/api-contracts/tests scripts

.PHONY: help setup doctor lint format typecheck imports test secrets secrets-guard contracts contract-check verify up down status start worker e2e eval demo demo-salon demo-versions demo-proposals demo-brain demo-gift whatsapp-sim start-live whatsapp-tunnel record-interview record-documents record-preferences record-whatsapp record-diary record-diary-change record-simulation billing-catalog billing-adjust billing-close billing-card billing-collect billing-shadow flow inbox board

help: ## Show this list
	@echo "Targets:"
	@grep -E '^[a-z0-9_-]+:.*## ' $(MAKEFILE_LIST) | sed -E 's/^([a-z0-9_-]+):.*## (.*)$$/  \1|\2/' | awk -F'|' '{ printf "  %-18s %s\n", $$1, $$2 }'

setup: ## Install Python and JS dependencies and the git pre-commit hook (idempotent)
	@sh scripts/doctor.sh
	uv sync --locked --all-packages
	pnpm install --frozen-lockfile
	@if [ "$$CLAUDE_CODE_REMOTE" = true ]; then echo "a cloud machine: the browser tests use its own Chrome (T336)"; \
	else set -x; $(PNPM) exec playwright install chromium; fi
	uv run --locked pre-commit install

doctor: ## Check that uv (at the version pinned in pyproject.toml), Python 3.12, Node 24, pnpm 12, gitleaks and pre-commit are present
	@sh scripts/doctor.sh

lint: ## ruff check + format check, eslint, prettier check, status blocks and inbox (flow.py check)
	$(UV_RUN) ruff check .
	$(UV_RUN) ruff format --check .
	$(PNPM) exec eslint --max-warnings 0 .
	$(PNPM) exec prettier --check .
	python3 scripts/flow.py check

format: ## Apply ruff format, ruff --fix and prettier --write
	$(UV_RUN) ruff check --fix .
	$(UV_RUN) ruff format .
	$(PNPM) exec prettier --write .

typecheck: ## mypy (strict) and tsc --noEmit
	@node scripts/check-workspace-scripts.mjs
	$(UV_RUN) mypy $(PY_PATHS)
	$(PNPM) -r run typecheck
	$(PNPM) exec tsc -p tests/e2e

# T016: the import-boundary check of ADR-001. The contracts in pyproject.toml mirror the
# may-import table of docs/architecture/overview.md section 3. No stack or .env needed;
# pyproject.toml is named so a stray .importlinter or setup.cfg cannot replace it;
# --no-cache keeps .import_linter_cache out of the tree; COLUMNS stops rich wrapping the
# contract names at 80 columns when the output is not a terminal.
imports: ## Import-boundary contracts (import-linter, overview section 3); a stage of make verify
	COLUMNS=120 $(UV_RUN) lint-imports pyproject.toml --no-cache --no-logo

test: ## pytest and vitest (unit tests)
	@node scripts/check-workspace-scripts.mjs
	env -u LLM_RECORD $(UV_RUN) pytest
	$(PNPM) -r run test

secrets: ## gitleaks scan of committed history
	@s=$$(git rev-parse --is-shallow-repository 2>/dev/null); \
	if [ "$$s" = "true" ]; then echo "secrets: this clone is shallow, so the history scan would be incomplete; run: git fetch --unshallow (in CI keep fetch-depth: 0 on actions/checkout)" >&2; exit 1; \
	elif [ "$$s" != "false" ]; then echo "secrets: could not confirm a full git history (not a git repository, or git failed or is older than 2.15); scan not run" >&2; exit 1; fi
	gitleaks git --redact --no-banner .

# T023: proves the shallow-clone guard above still fails closed. It runs `make secrets` from
# this Makefile in throw-away fixture repositories, with a fake gitleaks that records each call;
# the real gitleaks never runs here. A separate target, so `make secrets` stays the scan alone.
secrets-guard: ## Regression check of the make secrets shallow-clone guard (T021); a stage of make verify
	@MAKE="$(MAKE)" sh scripts/check-secrets-guard.sh

contracts: ## Regenerate packages/api-contracts from the API
	$(UV_RUN) python packages/api-contracts/scripts/contracts.py generate

contract-check: ## Fail if the committed OpenAPI or TS types are stale
	$(UV_RUN) python packages/api-contracts/scripts/contracts.py check

verify: ## The gate for every task: doctor, lint, typecheck, imports, test, secrets-guard, secrets, integration and tenant-isolation (need make up), contract-check, llm-replay, build
	@MAKE="$(MAKE)" sh scripts/verify.sh

# T005: the last stage of `make verify`. `next build` catches what lint, tsc and the unit tests
# do not (CSS and module resolution, server/client boundaries, prerendering).
.PHONY: build
build: ## Production build of the web app (next build); a stage of make verify
	$(PNPM) --filter @aibos/web --fail-if-no-match run build

# T391: STACK=second uses a second stack beside the main one (scripts/stacks.txt), for tests that should not wait:
# `make up STACK=second` once in a worktree, and its .env remembers it. An exported STACK does not count.
STACK_ENV = $(if $(filter command line,$(origin STACK)),AIBOS_STACK='$(STACK)' ,)
ifeq ($(origin STACK),command line)
ifneq ($(filter-out up down status,$(MAKECMDGOALS)),)
$(error STACK= goes with make up, down and status only; a worktree keeps the stack of its last `make up STACK=...`)
endif
endif
up: ## Start the local Supabase stack (Docker), sync .env, print health; safe to repeat (STACK=second: a second one for tests)
	@$(STACK_ENV)sh scripts/stack.sh up

down: ## Stop the local Supabase stack; your local data is kept
	@$(STACK_ENV)sh scripts/stack.sh down

status: ## Check the health of the local stack without starting anything
	@$(STACK_ENV)sh scripts/stack.sh status

# T067: the stack, the API and the web app (dev mode) in one terminal. T206 adds the job worker, which reads
# uploaded documents; `make worker` still runs it alone, with the sample job.
start: ## Start the stack, the API, the web app and the job worker together; Ctrl-C stops all of them
	@sh scripts/start.sh

# T318 step 6: the same as `make start` but with the owner's own WhatsApp number instead of the simulator: the Graph adapter, the
# webhook on a listener of its own (port 8011, the only thing the tunnel reaches), the app secret and verify token from .env.
# It refuses to start with the simulator or the fake Graph on, a value missing, or the committed test values. Never part of
# `make verify`. The guide: docs/runbooks/whatsapp-phone.md
start-live: ## Like make start, but with the real WhatsApp test number (Meta); refuses if .env is not set for it
	@WHATSAPP_LIVE=1 sh scripts/start.sh

# T318 step 6: a TryCloudflare quick tunnel (no account) to the webhook listener of `make start-live`, and the callback URL to
# paste into Meta's dashboard. Needs cloudflared and `make start-live` running. WA_TUNNEL_ARGS=--dry-run prints the command and
# starts nothing. Never part of `make verify`.
whatsapp-tunnel: ## Open a tunnel to the webhook listener of make start-live and print the callback URL for Meta
	@test -d .venv || { echo "whatsapp-tunnel: this checkout is not set up yet. Run:  make setup   and then try again." >&2; exit 1; }
	@$(UV_RUN) python scripts/whatsapp_live.py tunnel $(WA_TUNNEL_ARGS)

# T034: the runnable worker. It enqueues one sample.ping for a fixed dev business, runs it
# and keeps waiting for jobs; Ctrl-C stops it. Needs the local stack (`make up`).
worker: ## Run the job worker with one sample job (needs make up; Ctrl-C stops it)
	$(UV_RUN) python -m aibos_workers --enqueue-sample

# T014: the integration stage of `make verify`. Needs the local stack (`make up`); it fails,
# never skips, when the database is unreachable. `make typecheck` does not cover
# tests/integration, so this target runs mypy on it first.
# T096: CI splits this stage in legs so they run side by side:
# `make integration INTEGRATION_GROUP=<worker|timeouts|setup|sources|receptionist|rest>`.
# worker and timeouts name their files (T096); setup, sources and receptionist (T238) are
# families named by globs, so a new file in a family joins it without an edit here.
# `rest` is the whole directory minus the files every other group names (--ignore), so a new
# test file outside the families always runs. No group means all of it. The variable counts
# only when it is on the command line of `make integration`: `make verify INTEGRATION_GROUP=...`
# runs the stage through a sub-make that sees it as an environment variable (scripts/verify.sh
# clears MAKEFLAGS), and the environment is ignored too.
# An unknown group fails before mypy or pytest start, so no empty path list can fall back to
# the unit tests (`testpaths`).
INTEGRATION_GROUPS := worker timeouts setup sources receptionist rest
null :=
space := $(null) $(null)
INTEGRATION_WORKER_FILES := tests/integration/test_worker_process.py tests/integration/test_job_queue.py tests/integration/test_job_role.py
INTEGRATION_TIMEOUTS_FILES := tests/integration/test_user_transaction_deadline.py tests/integration/test_user_server_bounds.py tests/integration/test_audit_events.py
INTEGRATION_SETUP_FILES := $(sort $(wildcard tests/integration/test_onboarding*.py tests/integration/test_interview*.py tests/integration/test_setup_*.py))
INTEGRATION_SOURCES_FILES := $(sort $(wildcard tests/integration/test_suggestions*.py tests/integration/test_conflict*.py tests/integration/test_preferences*.py tests/integration/test_owner_changes*.py tests/integration/test_conversation_evals*.py tests/integration/test_extraction*.py tests/integration/test_document*.py tests/integration/test_website*.py tests/integration/test_sources*.py))
INTEGRATION_RECEPTIONIST_FILES := $(sort $(wildcard tests/integration/test_receptionist*.py tests/integration/test_whatsapp*.py tests/integration/test_booking*.py tests/integration/test_google*.py tests/integration/test_simulation*.py tests/integration/test_worker_google*.py))
ifeq ($(origin INTEGRATION_GROUP),command line)
INTEGRATION_SELECTED := $(INTEGRATION_GROUP)
else
INTEGRATION_SELECTED :=
endif
INTEGRATION_PATHS = $(strip \
	$(if $(INTEGRATION_SELECTED),,tests/integration) \
	$(if $(filter worker,$(INTEGRATION_SELECTED)),$(INTEGRATION_WORKER_FILES)) \
	$(if $(filter timeouts,$(INTEGRATION_SELECTED)),$(INTEGRATION_TIMEOUTS_FILES)) \
	$(if $(filter setup,$(INTEGRATION_SELECTED)),$(INTEGRATION_SETUP_FILES)) \
	$(if $(filter sources,$(INTEGRATION_SELECTED)),$(INTEGRATION_SOURCES_FILES)) \
	$(if $(filter receptionist,$(INTEGRATION_SELECTED)),$(INTEGRATION_RECEPTIONIST_FILES)) \
	$(if $(filter rest,$(INTEGRATION_SELECTED)),tests/integration $(addprefix --ignore=,$(INTEGRATION_WORKER_FILES) $(INTEGRATION_TIMEOUTS_FILES) $(INTEGRATION_SETUP_FILES) $(INTEGRATION_SOURCES_FILES) $(INTEGRATION_RECEPTIONIST_FILES))))

.PHONY: integration
integration: ## Integration tests against the local Postgres (needs make up; INTEGRATION_GROUP=worker, timeouts, setup, sources, receptionist or rest runs one part)
	@case "$(INTEGRATION_SELECTED)" in ""|$(subst $(space),|,$(INTEGRATION_GROUPS))) ;; *) echo "integration: unknown INTEGRATION_GROUP '$(INTEGRATION_SELECTED)'; use one of: $(INTEGRATION_GROUPS)" >&2; exit 2 ;; esac
	$(UV_RUN) mypy tests/integration
	env -u LLM_RECORD $(UV_RUN) pytest $(INTEGRATION_PATHS)

# T009: the tenant-isolation stage of `make verify` (a make target since T023). Like
# `make integration`: mypy first (`make typecheck` does not cover tests/), then pytest, which
# fails and never skips when Postgres is down; -rs prints the reason of any skip.
# T238: CI splits it in two legs, `make tenant-isolation TENANT_ISOLATION_GROUP=<matrix|rest>`,
# by the same rules as INTEGRATION_GROUP: `matrix` is the one slow file, `rest` is the directory
# minus it, so a new file always runs; the variable counts only on the command line; an unknown
# value fails before mypy or pytest; no group means all of it.
TENANT_ISOLATION_GROUPS := matrix rest
TENANT_ISOLATION_MATRIX_FILES := tests/tenant-isolation/test_isolation_matrix.py
ifeq ($(origin TENANT_ISOLATION_GROUP),command line)
TENANT_ISOLATION_SELECTED := $(TENANT_ISOLATION_GROUP)
else
TENANT_ISOLATION_SELECTED :=
endif
TENANT_ISOLATION_PATHS = $(strip \
	$(if $(TENANT_ISOLATION_SELECTED),,tests/tenant-isolation) \
	$(if $(filter matrix,$(TENANT_ISOLATION_SELECTED)),$(TENANT_ISOLATION_MATRIX_FILES)) \
	$(if $(filter rest,$(TENANT_ISOLATION_SELECTED)),tests/tenant-isolation $(addprefix --ignore=,$(TENANT_ISOLATION_MATRIX_FILES))))

.PHONY: tenant-isolation
tenant-isolation: ## Tenant-isolation suite against the local Postgres (needs make up; TENANT_ISOLATION_GROUP=matrix or rest runs one part; fails, never skips, if Postgres is unreachable)
	@case "$(TENANT_ISOLATION_SELECTED)" in ""|$(subst $(space),|,$(TENANT_ISOLATION_GROUPS))) ;; *) echo "tenant-isolation: unknown TENANT_ISOLATION_GROUP '$(TENANT_ISOLATION_SELECTED)'; use one of: $(TENANT_ISOLATION_GROUPS)" >&2; exit 2 ;; esac
	$(UV_RUN) mypy tests/tenant-isolation
	$(UV_RUN) pytest $(TENANT_ISOLATION_PATHS) -rs

# T105: the one recording session of the receptionist's cassettes. NOT a stage of
# `make verify`: it makes five real Haiku calls (about 0.002 USD; the budget the run
# enforces on itself is 0.25) and needs ANTHROPIC_API_KEY in the root .env and the stack
# (`make up`; the tool loop writes to a throwaway database). It refuses when a cassette
# exists. The budget is set here and the test refuses any value above 0.25.
.PHONY: record-receptionist
record-receptionist: ## Record the receptionist's cassettes: about 14 real Haiku calls (three conversations), cap 0.25 USD, one attempt (owner or orchestrator only)
	LLM_RECORD=1 LLM_RUN_BUDGET_USD=0.25 $(UV_RUN) pytest tests/integration/test_receptionist_cassettes.py -k test_record_receptionist_cassettes -rs -s

# T352: one booking in our own diary with a question, the same way (`make up`; the
# database is a throwaway one the test makes). The test refuses any budget above 0.25.
.PHONY: record-diary
record-diary: ## Record the own diary's booking cassette: about 6 real Haiku calls, cap 0.25 USD, one attempt (owner or orchestrator only)
	LLM_RECORD=1 LLM_RUN_BUDGET_USD=0.25 $(UV_RUN) pytest tests/integration/test_whatsapp_diary_cassettes.py -k test_record_diary_cassette -rs -s

# T353: a move and a cancellation of an appointment she booked, the same way.
.PHONY: record-diary-change
record-diary-change: ## Record the own diary's move-and-cancel cassette: about 4 real Haiku calls, cap 0.25 USD, one attempt (owner or orchestrator only)
	LLM_RECORD=1 LLM_RUN_BUDGET_USD=0.25 $(UV_RUN) pytest tests/integration/test_whatsapp_diary_cassettes.py -k test_record_diary_change_cassette -rs -s

# T344: the second receptionist's one booking chat, the same way (`make up`, no cassette yet). The
# test refuses any budget above 0.05.
.PHONY: record-simple
record-simple: ## Record the second receptionist's cassette: one booking chat, about 4 real Haiku calls, cap 0.05 USD, one attempt (owner or orchestrator only)
	LLM_RECORD=1 LLM_RUN_BUDGET_USD=0.05 $(UV_RUN) pytest tests/integration/test_receptionist_simple_cassettes.py -k test_record_simple_cassette -rs -s

# T203: the one recording session of the setup interview's cassette. NOT a stage of
# `make verify`: eight real Haiku calls (four turns of two; well under a cent, the budget
# the run enforces on itself is 0.25), needs ANTHROPIC_API_KEY in the root .env and the
# stack (`make up`; the turns write to a throwaway database). It refuses when the cassette
# exists, and the test refuses any budget above 0.25.
.PHONY: record-interview
record-interview: ## Record the setup interview's cassette: 8 real Haiku calls, cap 0.25 USD, one attempt (owner or orchestrator only)
	LLM_RECORD=1 LLM_RUN_BUDGET_USD=0.25 $(UV_RUN) pytest tests/integration/test_interview_cassettes.py -k test_record_interview_cassettes -rs -s

# T233: the same for the v2 setup agent (`onboarding/agent.py`; the flag's path, called directly): one conversation
# of seven turns (T234 added the decline, T235 the computed price and the bare yes), thirteen real Haiku calls plus one per reply a guard refused (13 in the committed file), into `cassettes/interview/interview_v2_first.json`. NOT a stage of
# `make verify`. Needs ANTHROPIC_API_KEY in the root .env and the stack (`make up`); it refuses when the cassette
# exists, and the test refuses any budget above 0.25. After it succeeds, empty `PENDING_RECORDING` in the test.
.PHONY: record-interview-v2
record-interview-v2: ## Record the v2 setup interview's cassette: 13 real Haiku calls (+1 per refused reply), cap 0.25 USD, one attempt (owner or orchestrator only)
	LLM_RECORD=1 LLM_RUN_BUDGET_USD=0.25 $(UV_RUN) pytest tests/integration/test_interview_v2_cassettes.py -k test_record_interview_v2_cassette -rs -s

# T206: the one recording session of the document reading's cassettes. NOT a stage of
# `make verify`: three real Haiku calls (two uploaded documents; well under a cent, the budget the
# run enforces on itself is 0.25), needs ANTHROPIC_API_KEY in the root .env and the stack (`make up`;
# the job writes to a throwaway database). It refuses when a cassette exists, and the test refuses
# any budget above 0.25.
.PHONY: record-documents
record-documents: ## Record the document reading's cassettes: 3 real Haiku calls, cap 0.25 USD, one attempt (owner or orchestrator only)
	LLM_RECORD=1 LLM_RUN_BUDGET_USD=0.25 $(UV_RUN) pytest tests/integration/test_document_cassettes.py -k test_record_document_cassettes -rs -s

# T211: the one recording session of the preferences suggestion's cassettes. NOT a stage of
# `make verify`: two real Haiku calls (an ordinary interview; one with an order pasted in an owner
# message; well under a cent, the budget the run enforces on itself is 0.25), needs ANTHROPIC_API_KEY
# in the root .env; no database, so no `make up`. It refuses when a cassette exists, and the test
# refuses any budget above 0.25. Whoever records empties PENDING_RECORDING in the same change.
.PHONY: record-preferences
record-preferences: ## Record the preferences suggestion's cassettes: 4 real Haiku calls, cap 0.25 USD, one attempt (owner or orchestrator only)
	LLM_RECORD=1 LLM_RUN_BUDGET_USD=0.25 $(UV_RUN) pytest tests/integration/test_preferences_cassettes.py -k test_record_preferences_cassettes -rs -s

# T315: the one recording session of the WhatsApp conversations' cassettes (a burst of three messages in one turn;
# a booking from a tap on her list). NOT a stage of `make verify`: about nine real Haiku calls (well under a cent,
# the budget the run enforces on itself is 0.25), needs ANTHROPIC_API_KEY in the root .env and the stack (`make up`;
# the turns write to a throwaway database that has T315's migration). It refuses when a cassette exists, and the
# test refuses any budget above 0.25. Whoever records empties PENDING_RECORDING in the same change.
.PHONY: record-whatsapp
record-whatsapp: ## Record the WhatsApp cassettes named in PENDING_RECORDING (T324: the returning customer, about 4 real Haiku calls), cap 0.25 USD, one attempt (owner or orchestrator only)
	LLM_RECORD=1 LLM_RUN_BUDGET_USD=0.25 $(UV_RUN) pytest tests/integration/test_whatsapp_cassettes.py -k test_record_whatsapp_cassettes -rs -s

# T306: the one recording session of the simulation's cassettes: ONE text run and ONE WhatsApp run of the demo salon's draft
# (30 scenarios each, played in-process by the scenario job's own code, not through the shared job queue). NOT a stage
# of `make verify`: 103 real Haiku calls in all (0.028 USD at the recording; well under 0.25 USD; the budget the run enforces on itself is
# 0.25, one budget for both runs, and no call that would pass it is sent), needs ANTHROPIC_API_KEY in the root .env and
# the stack with T306's migrations (`make up`; the runs write to a throwaway database). It refuses when a cassette exists
# and the test refuses any budget above 0.25. It prints the calls and the cost and writes the outcome (no model text) to
# tasks/evidence/T306/simulation-record-summary.json. Whoever records empties PENDING_RECORDING in the same change.
.PHONY: record-simulation
record-simulation: ## Record the simulation's cassettes: one text and one WhatsApp run, Haiku only, cap 0.25 USD, one attempt (owner or orchestrator only)
	LLM_RECORD=1 LLM_RUN_BUDGET_USD=0.25 $(UV_RUN) pytest tests/integration/test_simulation_cassettes.py -k test_record_simulation_cassettes -rs -s

# T104: stage 9 of `make verify`. Replays the recorded cassettes through the real Claude
# adapter, plus the static checks on the cassettes and the SDK import boundary. No key, no
# network, no stack: the provider variables are removed from the environment so a key in
# the shell can neither make a replay pass nor spend money (ANTHROPIC_LOG would make the
# SDK log prompts). `make test` also drops LLM_RECORD, so it can never record. Recording is opt-in and is not
# a target: see "Re-recording" in docs/process/testing.md.
.PHONY: llm-replay
llm-replay: ## LLM replay stage: recorded responses through the real adapter, no key, no network (a stage of make verify)
	env -u ANTHROPIC_API_KEY -u ANTHROPIC_BASE_URL -u ANTHROPIC_LOG -u LLM_RECORD $(UV_RUN) pytest apps/api/tests/llm/test_llm_replay.py apps/api/tests/llm/test_llm_boundaries.py -rs

# T013: browser tests, not a stage of `make verify` (the build and four servers would slow every
# laptop run). It builds the web app first so it never tests a stale build; Playwright then starts
# the API, the web app, a 503 stub and a second web server (tests/e2e/playwright.config.ts) on four
# free ports (picked by free-ports.mjs; a variable that is already set wins). One test:
# make e2e E2E_ARGS='-g journey'
E2E_ARGS ?=
e2e: ## Playwright end-to-end tests: builds the web app, starts its own servers on free ports (needs make up and make setup)
	@sh scripts/stack.sh status >/dev/null 2>&1 || { echo "e2e: the local stack is not up; run: make up" >&2; exit 1; }
	@$(PNPM) exec node tests/e2e/support/check-browser.mjs || { echo "e2e: Playwright's Chromium is not installed; run: make setup" >&2; exit 1; }
	$(MAKE) build
	@ports=$$(node tests/e2e/support/free-ports.mjs) && eval "$$ports" && \
		export E2E_API_PORT E2E_WEB_PORT E2E_STUB_PORT E2E_WEB_DOWN_PORT E2E_API_V2_PORT E2E_WEB_V2_PORT && \
		$(PNPM) exec playwright test -c tests/e2e/playwright.config.ts $(E2E_ARGS)

# T306 review S3: the targets that publish through the local tool (demo, demo-salon, demo-versions, demo-brain and
# eval's throwaway salon) say `APP_ENV=local` themselves; the tool refuses a stack where nobody said it (the setting's
# default is "local", which does not count).
# T108: the receptionist's Hebrew cases on the real model (Haiku only), three runs each, judged by code, on a
# throwaway copy of the demo salon (needs make up and ANTHROPIC_API_KEY in this checkout's .env). It refuses
# without EVAL_BUDGET_USD (at most 1.00). One case:  make eval EVAL_ARGS="--case known-fixed-price"
# The first complete clean run writes the baseline with  --write-baseline.
# The whole run (T212):  make eval EVAL_ARGS="--set all"  plays every set on ONE budget, then prints a summary.
# T229: how the setup agent holds a conversation:  make eval EVAL_ARGS="--set conversation"  (Haiku, 3 runs of 12 scenarios);
# EVAL_ARGS="--set conversation --estimate" prices a Sonnet/Opus comparison with no key; "--model ... --owner-approved-run" runs
# it only with the owner's yes; "--compare <results files>" reads the runs. Not part of --set all.
EVAL_ARGS ?=
eval: ## Real-model evals, costs money, capped by EVAL_BUDGET_USD (needs make up and a key in .env; EVAL_ARGS="--case <id>" or "--set all")
	APP_ENV=local $(UV_RUN) python scripts/run_evals.py $(EVAL_ARGS)

# T212: the empty start of the Phase 2 demo. An account of its own (demo-brain@example.com), so the owner's Phase 1
# salon is never in the way: no account, it makes one; an account with no business, it only prints; a business, it
# writes nothing and says how to start over. FRESH=1 removes that one account and its businesses, then makes it again
# (docker exec psql on the local database container; no other account is touched). Local only, like demo-salon.
# Needs make setup and make up. The guide: docs/runbooks/demo-phase-2.md
FRESH ?=
demo-brain: ## Make the empty account for the Phase 2 demo, print the sign-in and what to type (FRESH=1 starts over; needs make up)
	@test -d .venv && test -d node_modules || { echo "demo-brain: this checkout is not set up yet. Run:  make setup   and then try again." >&2; exit 1; }
	APP_ENV=local $(UV_RUN) python scripts/demo_brain.py $(if $(filter 1,$(FRESH)),--fresh)

# T315: play a WhatsApp customer of the demo salon. The real path (signed webhook, worker turn, the simulator's
# messaging adapter): needs make up, make demo and make start running in another terminal. WA_ARGS passes options, for
# example  make whatsapp-sim WA_ARGS="--script my.txt --html out.html". Local only. The guide: docs/runbooks/whatsapp-simulator.md
whatsapp-sim: ## Chat as a customer of the demo salon on WhatsApp, simulated (needs make up, make demo and make start)
	@test -d .venv && test -d node_modules || { echo "whatsapp-sim: this checkout is not set up yet. Run:  make setup   and then try again." >&2; exit 1; }
	APP_ENV=local $(UV_RUN) python scripts/whatsapp_sim.py $(WA_ARGS)

# T108: the demo of Phase 1. No live version: it makes the salon and publishes it. A live version: it writes
# nothing and says whether the Brain has unpublished edits. Then it prints the sign-in, `make start` and the
# playground address. Needs make setup and make up. The guide: docs/runbooks/demo-phase-1.md
demo: ## Make the demo salon (or leave yours alone), print the sign-in and the playground address (needs make up; repeatable)
	@test -d .venv && test -d node_modules || { echo "demo: this checkout is not set up yet. Run:  make setup   and then try again." >&2; exit 1; }
	APP_ENV=local $(UV_RUN) python scripts/demo_salon.py demo

# T101: the demo salon, for the owner to try on a laptop (needs make up). Both go through the
# demo user's own session and the Brain and snapshot services, refuse unless the stack is
# local, and can be repeated.
billing-catalog: ## Print the billing catalog and the next periods (B1; no stack). ARGS=--write-lock adds new price ids to the lock
	$(UV_RUN) python scripts/billing_catalog.py $(ARGS)

# T455 (ADR-040): an operator's credit or percent on the demo salon's next statement, and the period close shown on
# the demo salon (moves its billing one cycle back in the local database, then closes and prints the statement).
# Local only, like demo-salon. Needs make up, make setup and make demo-salon. Guide: docs/runbooks/billing.md
# example  make billing-adjust ARGS='--credit-minor 5000 --reason "goodwill"'   make billing-close ARGS=--no-age
billing-adjust: ## Give the demo salon a credit or percent off its next statement (ARGS='--credit-minor 5000 --reason ...'; needs make up)
	@test -d .venv && test -d node_modules || { echo "billing-adjust: this checkout is not set up yet. Run:  make setup   and then try again." >&2; exit 1; }
	APP_ENV=local $(UV_RUN) python scripts/billing_adjust.py $(ARGS)

billing-close: ## Close the demo salon's billing period now and print the statement (moves its billing back one cycle; ARGS=--no-age to not)
	@test -d .venv && test -d node_modules || { echo "billing-close: this checkout is not set up yet. Run:  make setup   and then try again." >&2; exit 1; }
	APP_ENV=local $(UV_RUN) python scripts/billing_close.py $(ARGS)

demo-salon: ## Make the Hebrew demo salon, publish it as the live version and print it (needs make up; repeatable)
	APP_ENV=local $(UV_RUN) python scripts/demo_salon.py salon

demo-versions: ## Raise a price, publish, roll back and restore, step by step (after make demo-salon; repeatable)
	APP_ENV=local $(UV_RUN) python scripts/demo_salon.py versions

# T201: about a dozen suggested facts for the demo salon, as if read from a sample website and a price list
# (packages/domain-schemas/demo-suggestions.he.json), for the owner to review on "המוח העסקי". It goes in through
# `suggest` as the demo user, edits nothing in the Brain and publishes nothing. Needs make demo-salon first.
demo-proposals: ## Add sample suggested facts to the demo salon, to review in the app (after make demo-salon; repeatable)
	APP_ENV=local $(UV_RUN) python scripts/demo_salon.py proposals

# T373: the gift of a regular customer, to try. Switches the demo salon to our own diary, writes seven months of
# invented visits through the diary's services and books one customer due a gift today and one in the middle. Local
# only; run again the same day it writes nothing. Needs make demo-salon first. Guide: docs/runbooks/regular-customer-gift.md
demo-gift: ## Give the demo salon a gift due today, one in the middle and months of visits (after make demo-salon; repeatable)
	@test -d .venv && test -d node_modules || { echo "demo-gift: this checkout is not set up yet. Run:  make setup   and then try again." >&2; exit 1; }
	APP_ENV=local $(UV_RUN) python scripts/demo_gift.py

# T457 (ADR-041): the card on file and the charge, on the demo salon. Local only. `billing-card` puts a demo card on it
# (its outcome decides what the demo gateway does with the next charge); `billing-collect` makes the salon due, waits for the
# worker's tick (make start runs it with the demo gateway) and prints each charge and the subscription's status; ARGS=--age
# moves the charges 15 days back so a retry is due, ARGS=--release releases a held statement. Guide: docs/runbooks/billing.md
# example  make billing-card ARGS='--card decline'   make billing-collect ARGS=--age
billing-card: ## Put a demo card on the demo salon (ARGS='--card approve|decline|insufficient|timeout-after|timeout-before|late'; needs make up)
	@test -d .venv && test -d node_modules || { echo "billing-card: this checkout is not set up yet. Run:  make setup   and then try again." >&2; exit 1; }
	APP_ENV=local $(UV_RUN) python scripts/billing_card.py $(ARGS)

billing-collect: ## Make the demo salon due for collection and print its payment state (ARGS=--age moves its charges back 15 days; ARGS=--release releases a held statement)
	@test -d .venv && test -d node_modules || { echo "billing-collect: this checkout is not set up yet. Run:  make setup   and then try again." >&2; exit 1; }
	APP_ENV=local $(UV_RUN) python scripts/billing_collect.py $(ARGS)

# T458 (ADR-038 note, plan 3.8): what the plan would have limited in the demo salon, beside its new contacts a day (counts only).
# Start the worker with `BILLING_ENFORCEMENT=shadow make start` first. Local only. ARGS='--days N' (1 to 90, default 14).
# Guide: docs/runbooks/billing.md
billing-shadow: ## Print what the plan would have limited in the demo salon, with new contacts per local day (ARGS='--days N'; needs make up)
	@test -d .venv && test -d node_modules || { echo "billing-shadow: this checkout is not set up yet. Run:  make setup   and then try again." >&2; exit 1; }
	APP_ENV=local $(UV_RUN) python scripts/billing_shadow.py $(ARGS)

# T332: dev process v3. Standard library only; reads files, git and `gh api`.
flow: ## One line per lane: status, pull request, CI, what it waits for; then slot, spend and inbox
	@python3 scripts/flow.py flow

inbox: ## Everything that waits for the owner, what stops work first
	@python3 scripts/flow.py inbox

board: ## Write tasks/BOARD.generated.md from the status blocks
	@python3 scripts/flow.py board
