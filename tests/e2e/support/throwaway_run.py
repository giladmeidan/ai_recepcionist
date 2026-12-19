"""`make e2e` against a THROWAWAY database, for a migration that is not on the shared
stack yet (T206). Local use only; CI's stack has every migration, so CI runs `make e2e`
as it is.

    uv run python tests/e2e/support/throwaway_run.py "-g documents"

`--cmd` runs any other command the same way, with `DATABASE_URL` pointed at the
throwaway database, for what needs the tables of a migration the shared stack does not
have yet (T224: the setup interview's eval, `make eval EVAL_ARGS="--set interview"`):

    uv run python tests/e2e/support/throwaway_run.py --cmd 'make eval EVAL_ARGS=...'

It makes a database with every migration (`tests/support/throwaway_db.py`: the same
fixture the integration tests use, with its stand-ins for Supabase's `auth` and
`storage` schemas). The API and the worker of `make e2e` use it through `DATABASE_URL`
(the API's login) and `WORKER_DATABASE_URL` (the worker's own login, T043: the worker
and the API's webhook door log in with it; before the migration window both are the
run's stand-in logins, `tests/support/throwaway_db.py` mode B), and the specs are told
where to put what they add with SQL (`E2E_BUSINESS_DATABASE`).
Users stay in the stack's own Auth: a trigger of this database adds a stand-in
`auth.users` row the first time a user becomes a member, which is all the stand-in
table needs. The database is dropped at the end. The shared database gets nothing.
"""

import os
import shlex
import subprocess
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(REPO))
os.chdir(REPO)

from aibos_api.core.settings import load_settings  # noqa: E402

from tests.support.throwaway_db import (  # noqa: E402
    API_LOGIN_OF,
    MIGRATIONS,
    psql,
    throwaway_database_with_principal,
    worker_password_from_environment,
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
    command = argv[2] if len(argv) > 2 and argv[1] == "--cmd" else None
    args = "" if command is not None else (argv[1] if len(argv) > 1 else "")
    extra = dict(item.split("=", 1) for item in argv[3 if command else 2 :])
    settings = load_settings()
    with throwaway_database_with_principal("t206e_", MIGRATIONS, []) as (
        name,
        principal,
    ):
        assert principal is not None, "no pinned role file: nothing to log in as"
        psql(name, TRIGGER)
        api_url = settings.engine_url.set(database=name)
        if name in API_LOGIN_OF:  # mode B: this database's stand-in API login
            login, password = API_LOGIN_OF[name]
            api_url = api_url.set(username=login, password=password)
        worker_url = settings.engine_url.set(
            database=name,
            username=principal.login,
            password=principal.password or worker_password_from_environment(),
        )
        env = {
            **os.environ,
            "DATABASE_URL": api_url.render_as_string(hide_password=False),
            "WORKER_DATABASE_URL": worker_url.render_as_string(hide_password=False),
            "E2E_BUSINESS_DATABASE": name,
            **extra,
        }
        what = "command" if command is not None else "e2e"
        print(f"{what} on the throwaway database {name}", flush=True)
        run = subprocess.run(
            shlex.split(command)
            if command is not None
            else ["make", "e2e", f"E2E_ARGS={args}"],
            env=env,
            check=False,
        )
        return run.returncode


if __name__ == "__main__":
    sys.exit(main(sys.argv))
