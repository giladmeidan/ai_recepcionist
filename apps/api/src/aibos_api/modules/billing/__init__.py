"""billing: the commercial engine (B1, ADR-038).

Money, billing periods and the price catalog.

The app owns every amount; a payment provider only charges what this module computed
(docs/plan/billing-foundation-plan.md). Nothing here touches a provider or the database
yet.
"""
