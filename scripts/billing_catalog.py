"""`make billing-catalog` (B1): print the billing catalog and the next billing periods.

No stack, no `.env`, no network. `--write-lock` adds the fingerprint of every price id
not yet in `billing-catalog.lock.json`; it never rewrites or removes one (a changed
price is a new id, ADR-038). `--zone` and `--anchor` choose the periods shown (default
Asia/Jerusalem, today's local date).
"""

from __future__ import annotations

import argparse
import json
import sys
from datetime import UTC, date, datetime
from zoneinfo import ZoneInfo

from aibos_api.modules.billing.catalog import (
    LOCK_PATH,
    fingerprints,
    load_catalog,
    lock_problems,
)
from aibos_api.modules.billing.money import Money
from aibos_api.modules.billing.periods import Cycle, period_number


def shekels(amount: Money) -> str:
    sign = "-" if amount.minor < 0 else ""
    whole, minor = divmod(abs(amount.minor), 100)
    return f"{sign}{whole}.{minor:02d} {amount.currency}"


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--write-lock", action="store_true")
    parser.add_argument("--zone", default="Asia/Jerusalem")
    parser.add_argument("--anchor", type=date.fromisoformat)
    args = parser.parse_args()

    catalog = load_catalog()
    lock: dict[str, str] = (
        json.loads(LOCK_PATH.read_text("utf-8")) if LOCK_PATH.exists() else {}
    )
    if args.write_lock:
        added = {k: v for k, v in fingerprints(catalog).items() if k not in lock}
        LOCK_PATH.write_text(
            json.dumps({**lock, **added}, indent=2, sort_keys=True) + "\n", "utf-8"
        )
        print(f"added {len(added)} price id(s) to {LOCK_PATH.name}")
        lock = {**lock, **added}

    zone = ZoneInfo(args.zone)
    anchor = args.anchor or datetime.now(UTC).astimezone(zone).date()
    vat = catalog.vat_basis_points(anchor)
    print(
        f"catalog v{catalog.version}"
        + (" (placeholder)" if catalog.placeholder else "")
    )
    print(f"VAT on {anchor}: {vat / 100:.2f}%")
    for price in catalog.prices:
        print(f"\n{price.id}  {shekels(price.amount)} before VAT, {price.cycle.value}")
        for allowance in price.allowances:
            over = allowance.overage
            extra = (
                f", then {shekels(Money(over.price_minor, price.currency))}"
                f" per {over.block}"
                if over
                else ", no overage"
            )
            print(f"  {allowance.metric}: {allowance.included} included{extra}")

    print(f"\nmonthly periods from {anchor} in {args.zone}:")
    for number in range(3):
        period = period_number(anchor, Cycle.MONTHLY, number, zone)
        print(
            f"  {number}: {period.first_day} to {period.end_day} ({period.days} days),"
            f" UTC {period.start.isoformat()} to {period.end.isoformat()}"
        )

    problems = lock_problems(catalog, lock)
    for problem in problems:
        print(f"lock: {problem}", file=sys.stderr)
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main())
