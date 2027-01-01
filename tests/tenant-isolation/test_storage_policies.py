"""What is left of Supabase Storage for documents (T206 step 2; T378).

Since T378 documents go to our own S3 storage. The originals already here stay in the
`documents` bucket, whose row is checked below, and the migration of T378 drops the one
policy by which a user could write into it.

The two closing tests are T378's: the drop closes the upload, and no policy that is left
on `storage.objects` reaches the `documents` bucket. The first of them shows it over
HTTP, on the real Storage of the shared stack. The shared stack never holds an unmerged
policy or bucket (workflow.md), so this file makes its OWN bucket and policy with
throwaway names (`t206pol<hex>`, dropped at the end, whatever happens) and builds the
policy from the TEXT of migration `documents_storage`, with only the bucket's name and
the policy's name replaced. The businesses: X is A's, who owns it.

Only the cleanup holds a key of the stack (it deletes the objects through the Storage
API, which a direct delete from SQL forbids); the API itself never does.
"""

import re
import secrets
import uuid
from collections.abc import Iterator
from dataclasses import dataclass
from pathlib import Path

import httpx
import pytest
from aibos_api.core.settings import Settings
from aibos_api.modules.sources.limits import CONTENT_TYPES

from tests.integration.conftest import AdminSql, AuthUser, stack_value
from tests.integration.test_businesses import Seed, Target, seed, settings_for
from tests.support.migration_window import flag_is_on, t378_applied

MIGRATIONS = Path(__file__).resolve().parents[2] / "supabase/migrations"
MIGRATION = MIGRATIONS / "20261206100001_documents_storage.sql"
# T378: the migration that closes the upload policy.
CLOSING = MIGRATIONS / "20270101120000_direct_uploads.sql"
CONTENT = b"price list"
TEN_MIB = 10 * 1024 * 1024


@dataclass(frozen=True)
class Salons:
    bucket: str
    mine: uuid.UUID  # A owns it
    a: AuthUser


def policies_of(text: str, bucket: str) -> str:
    """The `create policy ... on storage.objects` statements of the migration, for a
    throwaway bucket: policy names prefixed and `'documents'` replaced."""
    statements = re.findall(
        r"create policy \w+ on storage\.objects.*?;\n", text, flags=re.DOTALL
    )
    assert len(statements) == 1, "the migration's policies changed shape"
    made = []
    for statement in statements:
        statement = re.sub(
            r"create policy (\w+)", rf"create policy {bucket}_\1", statement
        )
        assert statement.count("'documents'") == 1
        made.append(statement.replace("'documents'", f"'{bucket}'"))
    return "\n".join(made)


def bucket_row_of(text: str, bucket: str) -> str:
    """The migration's own `insert into storage.buckets`, for a throwaway bucket: its
    private flag, size limit and type list are the real ones."""
    found = re.search(
        r"insert into storage\.buckets.*?on conflict.*?;\n", text, re.DOTALL
    )
    assert found is not None, "the migration's bucket row changed shape"
    row = found.group(0)
    assert row.count("'documents', 'documents'") == 1
    return row.replace("'documents', 'documents'", f"'{bucket}', '{bucket}'")


@pytest.fixture
def salons(
    admin_sql: AdminSql, auth_users: tuple[AuthUser, AuthUser], settings: Settings
) -> Iterator[Salons]:
    a, _ = auth_users
    bucket = f"t206pol{secrets.token_hex(4)}"
    target = Target("real", "postgres", settings_for(settings, "postgres"))
    (mine,) = seed(target, Seed(a.id, "X"))
    text = MIGRATION.read_text(encoding="utf-8")
    admin_sql(bucket_row_of(text, bucket))
    admin_sql(policies_of(text, bucket))
    try:
        yield Salons(bucket, mine, a)
    finally:
        cleanup(admin_sql, bucket, [a])


def cleanup(admin_sql: AdminSql, bucket: str, users: list[AuthUser]) -> None:
    """Remove what this run made, in the order Storage allows: its objects through the
    Storage API (a direct delete is refused), then the bucket, the policies and the
    businesses. Each step runs even if an earlier one failed."""
    base = stack_value("SUPABASE_URL")
    key = stack_value("SUPABASE_SECRET_KEY")
    headers = {"apikey": key, "Authorization": f"Bearer {key}"}
    try:
        names = admin_sql(
            f"select name from storage.objects where bucket_id = '{bucket}'"
        )
        if names:
            httpx.request(
                "DELETE",
                f"{base}/storage/v1/object/{bucket}",
                headers=headers,
                json={"prefixes": names},
                timeout=20,
            )
        httpx.delete(f"{base}/storage/v1/bucket/{bucket}", headers=headers, timeout=20)
    finally:
        admin_sql(
            f"drop policy if exists {bucket}_documents_objects_insert "
            "on storage.objects; "
            "delete from public.businesses where created_by in ("
            + ", ".join(f"'{u.id}'" for u in users)
            + ")"
        )
        assert admin_sql(
            f"select count(*) from storage.buckets where id = '{bucket}'"
        ) == ["0"]
        assert admin_sql(
            f"select count(*) from pg_policy where polname like '{bucket}%'"
        ) == ["0"]


class Storage:
    """Storage over HTTP as a signed-in user (the token only, as the API sends it)."""

    def __init__(self, bucket: str, admin_sql: AdminSql) -> None:
        self.bucket = bucket
        self.base = stack_value("SUPABASE_URL") + "/storage/v1"
        self.admin_sql = admin_sql

    def headers(self, who: AuthUser) -> dict[str, str]:
        return {"Authorization": f"Bearer {who.token}"}

    def put(self, who: AuthUser, path: str) -> httpx.Response:
        return httpx.post(
            f"{self.base}/object/{self.bucket}/{path}",
            headers={**self.headers(who), "Content-Type": "text/plain"},
            content=CONTENT,
            timeout=20,
        )

    def exists(self, path: str) -> bool:
        return self.admin_sql(
            f"select count(*) from storage.objects where bucket_id = '{self.bucket}' "
            f"and name = '{path}'"
        ) == ["1"]


@pytest.fixture
def storage(salons: Salons, admin_sql: AdminSql) -> Storage:
    return Storage(salons.bucket, admin_sql)


def by_policy(response: httpx.Response) -> bool:
    """Exactly the answer of a policy that said no: a 400 whose body says 403."""
    return response.status_code == 400 and response.json().get("statusCode") == "403"


def new_path(business: uuid.UUID) -> str:
    return f"{business}/{uuid.uuid4()}"


# --- the bucket's own row ------------------------------------------------------------


def test_the_migrations_bucket_row_is_private_10_mib_and_the_four_types() -> None:
    text = MIGRATION.read_text(encoding="utf-8")
    row = bucket_row_of(text, "documents")
    assert "false, 10485760" in row
    assert set(re.findall(r"'([a-z]+/[^']+)'", row)) == set(CONTENT_TYPES.values())


def test_on_ci_the_real_documents_bucket_is_that_row(admin_sql: AdminSql) -> None:
    """Where the stack applied the migration (CI, a fresh `supabase start`, and the
    shared stack after the window) the real bucket is the row the migration says."""
    rows = admin_sql(
        "select public::text || '|' || file_size_limit || '|' || "
        "array_to_string(array(select unnest(allowed_mime_types) order by 1), ',') "
        "from storage.buckets where id = 'documents'"
    )
    if not rows:
        assert not flag_is_on("CI"), "CI's stack has no `documents` bucket"
        return
    assert rows == [f"false|{TEN_MIB}|{','.join(sorted(CONTENT_TYPES.values()))}"]


def test_t378s_statement_closes_the_upload_to_the_owner_too(
    salons: Salons, storage: Storage, admin_sql: AdminSql
) -> None:
    """T378: documents go to the S3 storage now. The control first; then the new
    migration's own statement, on the throwaway policy."""
    assert storage.put(salons.a, new_path(salons.mine)).status_code == 200
    (statement,) = re.findall(
        r"^drop policy \w+ on storage\.objects;$",
        CLOSING.read_text(encoding="utf-8"),
        re.MULTILINE,
    )
    admin_sql(
        statement.replace(
            "documents_objects_insert", f"{salons.bucket}_documents_objects_insert"
        )
    )
    path = new_path(salons.mine)
    response = storage.put(salons.a, path)
    assert by_policy(response), response.text
    assert not storage.exists(path)


def test_with_every_migration_no_policy_reaches_the_documents_bucket(
    target: Target,
) -> None:
    """Not only the one policy T378 drops is gone: every policy left on
    `storage.objects` is held to a bucket of another name (this file's throwaway ones),
    so with RLS on, no user and no anonymous caller reads, writes, changes or deletes
    anything in `documents`."""
    if not t378_applied(target.database):  # `real` until the merge window
        pytest.skip(
            f"T378's migration is not on the {target.name} "
            "(declared absent in the registry)"
        )
    assert target.sql(
        "select relrowsecurity::text from pg_class "
        "where oid = 'storage.objects'::regclass"
    ) == ["true"]
    reaching = target.sql(
        "select polname from pg_policy, lateral (select "
        "coalesce(pg_get_expr(polqual, polrelid), '') || ' ' || "
        "coalesce(pg_get_expr(polwithcheck, polrelid), '') as rule) r "
        "where polrelid = 'storage.objects'::regclass "
        "and (position('bucket_id = ' in rule) = 0 "
        "or position($name$'documents'$name$ in rule) > 0)"
    )
    assert reaching == []
