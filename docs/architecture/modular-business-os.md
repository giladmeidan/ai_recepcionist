# Modular Business OS: where the code stands and what holds today

**Status: direction, not scope.** The owner's concept (2026-12-18) is in
[`docs/product/modular_business_os_concept.md`](../product/modular_business_os_concept.md). This page compares it with
the code as audited on 2026-12-18 (`main` at `9cd3d504`), says which of its rules a task must keep today (section 4),
and names what would bring each larger change (section 5). It adds no task. Scope is still the product plan and the
task brief (hard rule 2), and the plan's non-goals stand: one vertical, no CRM, no workflow builder.

When this page and the code disagree, the code is right and this page is fixed in the same pull request.

## 1. The concept in five lines

1. One multi-tenant platform. A **shared Core** (tenancy, users and roles, contacts, business knowledge,
   integrations, audit, billing account) plus **domain modules** a business turns on (Appointments, Orders, Catalog,
   Inventory, Leads, CRM, Payments).
2. A domain module owns its tables and rules, and shows a contract: actions, permissions, events, dependencies.
3. A central **entitlement** layer says which modules and limits a business has. The server checks it. The screens,
   the AI's list of actions and the outside interfaces all read the same answer.
4. The AI interprets and asks. It only calls actions that enabled modules expose, and code validates every one.
   The same action serves WhatsApp, a web page, the dashboard and later channels.
5. An industry template is a preset, never a code path. Build nothing before there is a use for it.

## 2. Words

The concept's words and ours do not line up one to one. Use the right-hand column in tasks and reviews.

| The concept says | Here, today |
|---|---|
| Tenant | A business: every row carrying its `business_id` (overview, glossary). |
| Core | Not a package. The code modules that every business needs: `identity`, `audit`, `llm`, `brain`, `proposals`, `sources`, `onboarding`, `snapshots`, `receptionist` (the conversation core and contacts), `channels`, `integrations`, `billing`. `aibos_api.core` is something else: shared technical code that imports no module. |
| Module | Two meanings. A **code module** is one of the 14 packages under `aibos_api/modules`, with an import contract. A **domain module** is a business capability an owner would turn on. A domain module will be one or more code modules. No domain module exists as a unit yet. |
| Appointments module | Spread over four code modules: `tools` (`bookings`, `booking_claims`, `check_availability`, `create_booking`), `brain` (`services.duration_minutes`), `integrations` (`CalendarPort`), `receptionist` (rule 6 of the prompt, the `book` switch). |
| Leads module | `tools/leads.py` and the `leads` table: a customer who wanted a service and did not book. |
| Capability, action | A **tool**: a typed action with a permission, validated and run by `tools`. |
| Entitlement | Three separate things (section 3, row 4): what the plan includes (`billing`), what the owner switched on (the configuration in the snapshot), what is connected right now (a calendar). |
| Industry template | The requirement catalog, `packages/domain-schemas/salon-template.json` (ADR-025). |
| Domain event | Nothing yet. `audit_events` is a record nobody reacts to. `conversation_events` is the chat's log, read as state. |

## 3. Where the code stands

Built means a test or a contract would fail if it broke. File names are under `apps/api/src/aibos_api/modules`
unless they say otherwise.

| # | The concept | As built | Gap |
|---|---|---|---|
| 1 | Shared Core (concept 2A) | Built: businesses, members and four roles, contacts with channel identities, the Brain with approval and versions, connections with sealed credentials, audit, a billing account and subscription. | No notifications (IN-4, T407, Phase 4). Contacts belong to `receptionist`, not to a core module of their own. Staff are Brain rows (`employees`, used for answers only), not users. |
| 2 | Domain modules, enabled per business (2B) | Not built as a unit. One capability, booking, exists and is switched per business by `configuration.book`. No shared table has grown industry columns: only `services.duration_minutes` and the break columns of `business_hours` matter to one kind of business. | A second capability has no place to go yet. `publish_blockers` (`snapshots/document.py`) refuses a business with no services or no weekly hours. |
| 3 | The AI sees only what this business may do; code validates (2C) | Built. `tools/chat.py` (`chat_permissions`, `chat_tools`) makes the list per chat from the pinned configuration and whether a calendar exists; a caller can only narrow it. `tools/service.py` (`execute`) and `tools/booking.py` (`execute_calendar_tool`) check tool, permission, schema, the pinned snapshot, limits and idempotency, whatever the model asked. The setup agent has no tools at all, only schema-constrained output. | The plan is not an input to the list. The tools are in three hand-joined tables (`REGISTRY`, `EXECUTABLE`, `CALENDAR_TOOLS`) with two definition types; a new action touches about eight places (contracts, definition, `chat.py`, `pinned.py`, `Configuration`, the closed `Outcome` literal and `TOOL_OF_OUTCOME`, prompt text, the inbox and simulation outcome tables). |
| 4 | One entitlement layer for server, screens and AI (4) | Partly. The catalog is data (`billing-catalog.v1.json`: prices carry `features` and `allowances`; two features, `receptionist.whatsapp` and `receptionist.booking`; a placeholder, not a pricing decision). Prices and plan logic live only in `billing` (contract `billing-usage`). `billing/entitlements.py` decides, **in shadow only**: one call site (`channels/turn.py`), after the reply is sent, an audit record and nothing else. `BILLING_ENFORCEMENT` accepts `off` and `shadow`. | "May this business book?" has four answers that never meet: `configuration.book` (snapshot), a calendar exists (`integrations`), `outside_hours` (`tools/policy.py`), the plan's `receptionist.booking` (record only). The web app reads no plan or capability to decide what to show. |
| 5 | The same action from every interface (2C, 8) | Partly. One core turn (`receptionist/turn.py`, `finish_turn`) serves the playground, the simulation and WhatsApp; `receptionist` imports no channel code (contract, invariant 15). | A booking, a message and a lead can only be made by a model's tool call: their functions need a `ToolContext` (conversation, turn, the previous reply) and no route creates one. Only a handoff has a code path (`tools.record_code_handoff`). There is no customer-facing page (RC-6 is Later). |
| 6 | Contracts, private tables (3, 6) | Imports: built. One `module-<name>` contract for each of the 14 code modules, held equal to the overview's table by `test_import_boundaries.py`. Tables: not checked. Imports are analysed, SQL strings are not, and code reads other modules' tables in SQL: 58 places in 19 files, 34 of them `channels` reading the receptionist's chat tables (the list is in the overview, section 3). No cross-module write was found. Relations between modules are composite foreign keys on `(business_id, id)`, so a row cannot point across businesses. | No capability manifest. A dependency that is only SQL is invisible to the contracts: `billing` may import `identity` and `audit` only, and reads `conversations`. |
| 7 | Tenant isolation as a platform invariant (6) | Built, and the strongest part. `tests/tenant-isolation/test_schema_self_check.py` fails closed on any table without `business_id`, forced RLS and the membership policy shape, and demands an isolation case per table (50 in the matrix). The auth context is set per transaction in one place (`identity`, `user_session_scope`); jobs run as the job principal for one business (ADR-020). | Role checks are per call (`require_role`), backed by the policies. Nothing to change. |
| 8 | Domain events (7) | Not built: nothing has needed one. A side effect that must not be lost is a direct call in the same transaction (a confirmed booking, a sent part and an answered turn each write the usage ledger with their own row). Deferred work is a keyed job enqueued in the same transaction (`enqueue_once`; a customer message wakes one `channels.whatsapp_turn` per contact). Handlers are idempotent. The billing ticks poll. | No named event, no second consumer. No trigger in the database (rule T6). |
| 9 | Setup recommends by business type; templates are presets (5) | Partly. The template is data (34 requirements with tier, group, dependencies, `applies_if`, what satisfies them, panels and texts) and coverage is computed (ADR-025). The v2 setup engine holds no vertical word; a test keeps it so. `businesses.category` is copied into the snapshot and nothing branches on it. | One template for everyone: `salon_catalog()` takes no business and is called from 16 places. `category` is a database check of four salon kinds and `other`. Chapters and their order are code, with a twin in the web app. `Check`, `Predicate`, `PanelKind` and `PolicyTopic` are closed lists in Python. The receptionist's prompt, the tool descriptions, the v1 setup prompts and the sources prompts say "salon" in code. Setup never asks what the business does or offers a capability; booking is switched on in "הגדרות המזכירה". |
| 10 | A capability-aware dashboard (8) | Not built. The sidebar is one static list of 10 pages (`apps/web/src/components/sidebar-items.tsx`), not filtered by role, plan or capability. "מוח עסקי" has a fixed list of sections. `packages/ui` is generic; screens live in feature folders. | Right for one vertical and ten pages. |
| 11 | Do not over-build (9, 10) | Held: no agent framework (ADR-007, ADR-035), no workflow language (plan 5.5), deferred tools each with a trigger (plan 6.3). | None. |

## 4. What a task keeps today

These cost nothing now and keep the concept reachable. Rules 1 to 6 are already rules; the reference says where.
Rules 7 to 9 come from the concept. None asks anyone to change code that exists. A reviewer holds new work to them.

1. **No branch on the business's category or vertical.** Vertical knowledge is template data (plan 1.1, principle
   6). New product code and new prompts take vertical words from the template, as the v2 setup engine does. The
   "salon" wording in the prompts listed in row 9 stays until a task with an eval run changes it.
2. **An action is a tool with a permission, validated in code** (invariants 4 and 9). Never a behaviour that lives
   only in a prompt. What a business may do is decided on the server; a hidden button is never the check.
3. **Prices, plans and limits live in `billing` only.** Other modules call `billing/usage.py`, and `channels` also
   `billing/entitlements.py` (contract `billing-usage`, ADR-038).
4. **No new read of another module's table.** Call its service, or a named read file such as
   `tools/inbox_reads.py`. The reads that exist are listed in the overview, section 3; they are not a pattern to copy.
5. **Every new table has `business_id` and RLS, and belongs to one code module** (invariant 1). The schema check
   refuses anything else.
6. **No event bus, no trigger.** A side effect that must not be lost: a direct call to the owning module's service
   in the same transaction. One that can wait: a keyed job enqueued in that transaction. That pair already gives what
   an outbox gives.
7. **A fact that only one kind of business has gets its own table, not a nullable column on a shared Brain table.**
8. **A new capability is not woven into `receptionist` or `channels`.** They stay the conversation core and the
   transport. The capability's rules go beside its tables.
9. **Nothing is built for a module with no user.** No orders, catalog or inventory table, no module registry, no
   capability manifest, no generic "module settings" until a board row asks (hard rule 2; workflow, "do not build
   what has no user yet").

## 5. What would bring each change

Not board rows. Each is here so the task that meets its trigger knows what it opens. B to E each need an ADR.

| | Trigger | What it opens |
|---|---|---|
| A | The owner turns billing `enforce` on (its own row and yes) | The plan becomes an input where the configuration already is: `chat_permissions`. One read answers "what may this business do now" from three sources (plan, configuration, connection) and feeds the tool list, the settings and publish screens and the gates. The plan is read live each turn, like the calendar. It is not compiled into the snapshot: a snapshot is immutable and pinned, a subscription can lapse mid-conversation. |
| B | A second vertical that also takes appointments (a cosmetician, a trainer) | A template chosen per business (`salon_catalog()` becomes a lookup by business); `category` widened or replaced by a template id (a migration); chapters and their order read from the template; the vertical noun in every prompt from the template (v1 setup prompts retired); simulation lines and eval sets per template. A prompt change, so the eval sets run again. This is the cheaper next step: the data model already fits. |
| C | The first business that does not take appointments (orders) | A new domain module with its own tables, tools and screens. Before it: one tool registry (one definition type; the outcome list and the permission map built from it); snapshot schema v3 with a section per capability; `publish_blockers` and the simulation's scenarios made to depend on what is on; the sidebar and "מוח עסקי" sections filtered by the same capability read as A; booking moved out of `tools` into a code module of its own; contacts moved from `receptionist` to a module both can use. |
| D | An action needed outside a chat: the owner books from the dashboard, a public booking page (RC-6), cancel or reschedule (WF-7) | The booking is split into a command (business, contact, service, start, actor; its own idempotency key) and the tool that wraps it with the conversation's rules (the confirmation by the previous reply, the per-chat limits). The command keeps the two-phase write around the calendar (ADR-030). |
| E | Owner notifications (IN-4, T407, Phase 4), or any second reaction to "a handoff was asked" or "a booking was made" | The first named events: a fixed name and a versioned payload, written as a keyed job in the transaction of the fact, one idempotent consumer each. Until a second consumer exists, a direct call is simpler and safer. |

## 6. The concept's decisions to preserve, one by one

| Decision to preserve (concept, section 11) | Today |
|---|---|
| Shared Core and independently owned domain modules | The Core is there. Import boundaries are enforced; table boundaries are a rule the code partly breaks. Domain modules: none as a unit. |
| Activation through centralized entitlements | The catalog and the decision exist in shadow; nothing reads them to allow or hide. Trigger A. |
| Templates are presets, not code paths | True for the catalog and the v2 engine. Not yet for the prompts, the chapters and the category list. Trigger B. |
| AI orchestrates explicit capabilities; code enforces | Held, by invariants 4, 8 and 9 and their tests. |
| Cross-module workflows use documented events and contracts | Contracts for imports: yes. Events: none yet (rule 6). Trigger E. |
| One capability serves many channels | The conversation does. A single action outside a conversation does not. Trigger D. |
| Extensibility without premature generalization | Held (row 11, rule 9). |

## 7. Open for the owner

1. **Which comes second: another appointment vertical (B) or orders (C)?** B is a template and wording change.
   C is a new domain module and the refactors listed with it. Nothing in Phase 3 or the pilot needs either.
2. **The product plan.** Its non-goals still say "verticals other than salons and beauty", "a general CRM or ERP"
   and "billing, metering". The billing foundation was built on the owner's word with a plan of its own
   (`docs/plan/billing-foundation-plan.md`); section 7.2 of the plan does not list `billing`. If the concept is the
   direction, a v1.9 note in the plan should say so and keep the MVP scope as it is.
3. **The reads of another module's table** (overview, section 3). Leave them as listed debt, or give
   `conversations`, `conversation_events` and `llm_calls` named read files like `tools/inbox_reads.py`. Not urgent:
   they are reads, in one process, under RLS. They start to cost at trigger C, when contacts and chats get a second
   reader.
