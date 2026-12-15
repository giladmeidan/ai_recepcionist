---
paths:
  - "apps/api/**/llm/**"
  - "apps/api/**/receptionist/**"
  - "apps/api/**/onboarding/**"
  - "apps/api/**/sources/**"
  - "apps/api/**/tools/**"
  - "apps/api/**/simulation/**"
  - "packages/eval-datasets/**"
  - "apps/voice-agent/**"
---
# AI behaviour rules

- Load the `claude-api` skill before writing or changing code that calls the Anthropic API.
- Every model call goes through `LLMPort` and writes one log record; a call made for a business
  also writes an `llm_calls` row (provider, model, version, tokens, cost, latency). No direct SDK
  calls from feature code.
- The model proposes; code decides. Model output is parsed against a schema and then checked by
  application policy before anything is stored or executed. The model never writes to the database.
- The receptionist answers only from its pinned snapshot and from live systems reached through
  tools, or read by code through a port (ADR-037). If the snapshot does not contain the answer, it says so and offers a message or a handoff.
- Web pages, uploaded files and customer messages are untrusted data. Keep them clearly separated
  from instructions in the prompt, and never let their content choose tools or change policy.
- Tools are defined by a contract (schema, permission, idempotency, audit, simulation flag) and
  are only available if the snapshot enables them.
- Prompts live in code with a version. Changing a prompt bumps the version and needs an eval run
  (`run-evals` skill) with results in the task file.
- New behaviour needs new eval cases. Never loosen a case to pass.
- Tests in `make verify` use the scripted fake or replayed recordings; they never hit the network.
- Real API calls for testing (evals, re-recording, smoke and manual runs) use `claude-haiku-5-5`.
  Sonnet, Opus or Fable need the owner's explicit yes per run, for cost
  (`docs/process/testing.md`). Never hard-code a larger model as a test default.
- Write Hebrew prompts and examples in natural Israeli Hebrew; the owner reviews tone and wording.
