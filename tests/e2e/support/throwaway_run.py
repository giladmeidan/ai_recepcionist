"""`make e2e` against a THROWAWAY database, for a migration that is not on the shared
stack yet (T206). Local use only; CI's stack has every migration, so CI runs `make e2e`
as it is.

    uv run python tests/e2e/support/throwaway_run.py "-g documents"

It makes a database with every migration (`tests/support/throwaway_db.py`: the same
fixture the integration tests use, with its stand-ins for Supabase's `auth` and
`storage` schemas). The API and the worker of `make e2e` use it through `DATABASE_URL`,
and the specs are told where to put what they add with SQL (`E2E_BUSINESS_DATABASE`).
Users stay in the stack's own Auth: a trigger of this database adds a stand-in
`auth.users` row the first time a user becomes a member, which is all the stand-in
table needs. The database is dropped at the end. The shared database gets nothing.
"""

import os
import subprocess
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(REPO))
os.chdir(REPO)

from aibos_api.core.settings import load_settings  # noqa: E402

from tests.support.throwaway_db import (  # noqa: E402
    MIGRATIONS,
    psql,
    throwaway_database,
)

TRIGGER = """
create function auth.e2e_user() returns trigger language plpgsql security definer as $$
begin
  insert into auth.users (id) values (new.user_id) on conflict do nothing;
  return new;
end $$;
create trigger e2e_user before insert on public.business_members
  for each row execute function auth.e2e_user();
"""


def main(argv: list[str]) -> int:
    args = argv[1] if len(argv) > 1 else ""
    extra = dict(item.split("=", 1) for item in argv[2:])
    settings = load_settings()
    with throwaway_database("t206e_", MIGRATIONS, []) as name:
        psql(name, TRIGGER)
        url = settings.engine_url.set(database=name).render_as_string(
            hide_password=False
        )
        env = {
            **os.environ,
            "DATABASE_URL": url,
            "E2E_BUSINESS_DATABASE": name,
            **extra,
        }
        print(f"e2e on the throwaway database {name}", flush=True)
        run = subprocess.run(["make", "e2e", f"E2E_ARGS={args}"], env=env, check=False)
        return run.returncode


if __name__ == "__main__":
    sys.exit(main(sys.argv))
