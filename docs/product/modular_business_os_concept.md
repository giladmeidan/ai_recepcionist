# Modular Business OS: architectural concept

**Status: the owner's direction, not scope** (given 2026-12-18 as a Word document; this is its text, unchanged except
for Markdown). Nothing here adds a task, a module or a business type. Scope stays `product_plan.md` and the task brief
(hard rule 2). What the code already does about each point, what it does not, and the rules that hold today:
[`docs/architecture/modular-business-os.md`](../architecture/modular-business-os.md).

A platform architecture for supporting different small-business operating models through a shared core and
independently configurable business capabilities.

## 1. Product architecture principle

Build one multi-tenant Business OS platform, not a collection of industry-specific applications and not one universal
workflow that tries to model every business. Each business receives a tailored operating environment assembled from a
shared platform core and a set of optional domain modules.

The platform should support businesses with fundamentally different operating models: appointments for salons, orders
for butcher shops and bakeries, service requests for electricians, and product/catalog workflows for retail stores.

## 2. High-level architecture

### A. Shared Business Core

The Core provides capabilities required across most businesses. It owns common identity, tenancy, access control,
business profile and foundational records.

- Tenant and business management: business identity, settings, locations and lifecycle.
- Users, staff, roles and permissions.
- Shared customer/contact records and communication preferences.
- Business knowledge and operating policies used by staff and AI.
- Notifications, integrations, audit history and common platform services.
- Shared billing account and subscription relationship.

### B. Domain modules

Each module represents a distinct business capability with its own domain model, rules, workflows, APIs and user
interface. Modules are enabled per business only when relevant.

- Appointments: services, staff availability, booking rules, reservations and cancellations.
- Orders: product or service orders, order lifecycle, fulfillment and customer updates.
- Catalog: products, variants, pricing and customer-facing listings.
- Inventory: stock levels, adjustments and reservations.
- Leads / Service Requests: inquiries, job details, estimates and work scheduling.
- CRM: customer history, segmentation and relationship workflows.
- Payments: payment collection, refunds and billing-related workflows.

Modules should be independently evolvable. A business should not need the Appointments module merely because another
business uses it. Avoid a universal mega-schema containing large numbers of nullable, industry-specific fields.

### C. AI and automation layer

AI is a cross-cutting interaction and orchestration layer, not the owner of business rules or domain data. It
interprets requests, gathers missing information and invokes explicit capabilities exposed by enabled modules.

- The AI can only discover and invoke actions available to that tenant and its enabled modules.
- Domain modules validate inputs, permissions, availability, pricing and business rules deterministically.
- The AI must not invent capabilities, bypass validation or write directly around module boundaries.
- The same module actions should be usable by WhatsApp, a web booking/order interface, the business dashboard and
  future channels.

## 3. Module contracts and boundaries

Every module should expose a clear contract rather than leaking its internal database structure to other modules. A
contract typically includes:

- A capability manifest: what the module does and which features/actions it exposes.
- Tenant-scoped APIs or application services for queries and commands.
- Permission requirements and validation rules.
- Events emitted when important domain changes occur.
- Dependencies on shared Core capabilities or other modules, declared explicitly.

For example, Orders owns order creation and order status. Inventory owns stock accounting. When an order is accepted,
Orders may emit an OrderPlaced event; Inventory can react according to configured policy. Neither module should
directly manipulate the other module's internal tables.

## 4. Module activation and entitlements

Maintain a central entitlement/configuration layer that records which modules and plan limits apply to each business.
This is the source of truth for product access and subscription enforcement.

- A tenant can have zero or more enabled modules.
- Each module can have plan tiers, usage limits or optional capabilities.
- Entitlements are checked by the backend, not only hidden in the UI.
- The UI, AI action catalog and external interfaces should all reflect the same entitlements.
- Billing plans should map to entitlements; pricing logic should not be scattered across modules.

Keep commercial packaging separate from domain logic. A pricing change should not require rewriting appointment or
order behavior.

## 5. Business setup and configuration

Onboarding should identify the business type and operating model, then recommend a relevant starting configuration.
Business type is a guide for recommendations, not a hard architectural constraint.

- Ask only for information needed to activate the selected capabilities.
- Offer relevant modules and explain their purpose; allow the owner to accept or decline recommendations.
- Apply industry templates as configuration presets, not as separate codebases.
- Allow a business to enable additional modules later or change its operating model.
- Do not expose irrelevant setup steps or collect data solely for hypothetical future modules.

A butcher shop might start with Catalog and Orders; a salon might start with Appointments; an electrician might start
with Leads / Service Requests. Shared Core capabilities remain consistent.

## 6. Data architecture and tenant isolation

- Every business-owned record must be scoped to a tenant/business and protected by server-side authorization.
- Use explicit ownership boundaries: Core owns shared entities; each domain module owns its domain records.
- Model relationships between modules through stable identifiers and documented contracts.
- Avoid cross-tenant reads, shared semantic caches without tenant isolation, or AI context that mixes businesses.
- Record important state changes and sensitive actions in an auditable way.

The architecture should make tenant isolation a platform invariant, not a convention each feature implements
independently.

## 7. Events and cross-module workflows

Use explicit domain events for workflows that cross module boundaries. Events should describe facts that have already
happened, not vague instructions. Consumers should be idempotent and tolerate retries.

- Example: OrderPlaced → Inventory reserves or adjusts stock → Notifications informs the customer.
- Example: AppointmentBooked → Notifications sends confirmation → CRM updates customer activity.
- Use asynchronous processing for non-critical side effects; keep critical validation and state transitions inside the
  owning module.
- Define event ownership, versioning, retry behavior and failure visibility.

## 8. User experience architecture

The dashboard should be capability-aware. It presents a business-specific workspace assembled from enabled modules
rather than a fixed menu containing every possible feature.

- Navigation and dashboard widgets are generated from enabled capabilities and permissions.
- Each module owns its focused screens and workflows while following shared design and interaction conventions.
- The owner can discover and activate additional capabilities through a consistent module-management experience.
- Customer-facing booking, ordering or inquiry flows are separate interfaces that call the same backend module
  contracts.

## 9. Evolution strategy

Design the boundaries early, but do not build every module or a generic workflow builder in advance. Start with the
current receptionist use case and the smallest shared Core that it genuinely needs.

- Keep the current receptionist and its knowledge-acquisition flow focused.
- Introduce the first domain module when there is a validated use case (for example, Appointments).
- Add Orders as a separate domain when serving businesses that sell products or accept orders.
- Extract additional shared services only when multiple modules demonstrate the same need.
- Preserve the ability to add modules without redesigning tenant management, entitlements or AI action discovery.

## 10. Architectural non-goals

- Do not build a fully generic no-code business process builder as the foundation.
- Do not force all industries into one universal booking/order data model.
- Do not let the AI make authoritative business decisions or bypass deterministic domain services.
- Do not implement every possible module before validating demand.
- Do not make the business category permanently determine which capabilities a tenant may use.

## 11. Core architectural decisions to preserve

- Shared platform Core + independently owned domain modules.
- Tenant-specific module activation through centralized entitlements.
- Industry templates are presets, not separate products or code paths.
- AI orchestrates explicit module capabilities; domain services enforce rules.
- Cross-module workflows use documented events and contracts.
- One capability can serve multiple channels and interfaces.
- Build for extensibility without prematurely generalizing the product.

Target architecture: one platform, a shared foundation, composable business capabilities, and a tailored operating
environment for each business.
