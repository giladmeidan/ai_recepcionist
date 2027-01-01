"""The policies on `storage.objects` over HTTP, with real tokens (T206 step 2,
criterion 5).

The real Storage of the shared stack, not a stand-in. The shared stack never holds an
unmerged policy or bucket (workflow.md), so this file makes its OWN bucket and policies
with throwaway names (`t206pol<hex>`, dropped at the end, whatever happens) and builds
the policies from the TEXT of migration `documents_storage`, with only the bucket's name
and the policies' names replaced. What passes here is what the migration says; CI, whose
stack applies the migration, is the proof of the real names.

The businesses: X is A's. V is B's, and A is only a viewer there. Y is B's, and A is not
a member. So over HTTP: A's owner writes into X; A's viewer is refused in V; B writing
into X is a stranger's write. Nobody reads an object at all and nobody can sign an
address for one: no SELECT policy (review S2; reading comes with the task that serves
originals). No update, no delete, no move; a path that is not `<uuid>/<uuid>` is
refused; `anon` does nothing. The throwaway bucket is made from the migration's own
bucket row (its type list and size limit), and `SupabaseStorage` sends one file of each
of our four types to it (review Q3).

Only the cleanup holds a key of the stack (it deletes the objects through the Storage
API, which a direct delete from SQL forbids); the API itself never does.
"""

import re
import secrets
import uuid
from collections.abc import Callable, Iterator
from dataclasses import dataclass
from pathlib import Path

import httpx
import pytest
from aibos_api.core.settings import Settings
from aibos_api.core.storage import StorageError, SupabaseStorage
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
    viewed: uuid.UUID  # B owns it, A is a viewer
    theirs: uuid.UUID  # B owns it, A is not a member
    a: AuthUser
    b: AuthUser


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
    a, b = auth_users
    bucket = f"t206pol{secrets.token_hex(4)}"
    target = Target("real", "postgres", settings_for(settings, "postgres"))
    mine, viewed = seed(target, Seed(a.id, "X"), Seed(b.id, "V"))
    (theirs,) = seed(target, Seed(b.id, "Y"))
    admin_sql(
        "insert into public.business_members (business_id, user_id, role) values "
        f"('{viewed}', '{a.id}', 'viewer')"
    )
    text = MIGRATION.read_text(encoding="utf-8")
    admin_sql(bucket_row_of(text, bucket))
    admin_sql(policies_of(text, bucket))
    try:
        yield Salons(bucket, mine, viewed, theirs, a, b)
    finally:
        cleanup(admin_sql, bucket, [a, b])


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

    def headers(self, who: AuthUser | None) -> dict[str, str]:
        if who is None:  # anon: the publishable key, no user
            key = stack_value("SUPABASE_PUBLISHABLE_KEY")
            return {"apikey": key, "Authorization": f"Bearer {key}"}
        return {"Authorization": f"Bearer {who.token}"}

    def put(
        self, who: AuthUser | None, path: str, *, upsert: bool = False
    ) -> httpx.Response:
        return httpx.post(
            f"{self.base}/object/{self.bucket}/{path}",
            headers={
                **self.headers(who),
                "Content-Type": "text/plain",
                "x-upsert": "true" if upsert else "false",
            },
            content=CONTENT,
            timeout=20,
        )

    def get(self, who: AuthUser | None, path: str) -> httpx.Response:
        return httpx.get(
            f"{self.base}/object/authenticated/{self.bucket}/{path}",
            headers=self.headers(who),
            timeout=20,
        )

    def sign(self, who: AuthUser, path: str) -> httpx.Response:
        return httpx.post(
            f"{self.base}/object/sign/{self.bucket}/{path}",
            headers=self.headers(who),
            json={"expiresIn": 3600},
            timeout=20,
        )

    def listing(self, who: AuthUser, prefix: str) -> list[str]:
        response = httpx.post(
            f"{self.base}/object/list/{self.bucket}",
            headers=self.headers(who),
            json={"prefix": prefix, "limit": 100},
            timeout=20,
        )
        assert response.status_code == 200, response.text
        return [item["name"] for item in response.json()]

    def exists(self, path: str) -> bool:
        return self.admin_sql(
            f"select count(*) from storage.objects where bucket_id = '{self.bucket}' "
            f"and name = '{path}'"
        ) == ["1"]


@pytest.fixture
def storage(salons: Salons, admin_sql: AdminSql) -> Storage:
    return Storage(salons.bucket, admin_sql)


def refused(response: httpx.Response) -> bool:
    """Storage's refusal: its own 4xx whose body says 403, 404 or 409 (a policy refusal
    is a 400 with `statusCode` 403; an object a caller may not see is a 404; a second
    write of a name that is there, without upsert, a 409)."""
    if response.status_code not in (400, 401, 403, 404, 409):
        return False
    return str(response.json().get("statusCode")) in ("401", "403", "404", "409")


def by_policy(response: httpx.Response) -> bool:
    """Exactly the answer of a policy that said no: a 400 whose body says 403."""
    return response.status_code == 400 and response.json().get("statusCode") == "403"


def new_path(business: uuid.UUID) -> str:
    return f"{business}/{uuid.uuid4()}"


def test_the_owner_writes_into_their_folder_and_nobody_reads_it_back(
    salons: Salons, storage: Storage
) -> None:
    path = new_path(salons.mine)
    written = storage.put(salons.a, path)
    assert written.status_code == 200, written.text  # our ES256 token is accepted
    assert storage.exists(path)
    # No SELECT policy: not the owner, not through a signed address, not by listing.
    assert refused(storage.get(salons.a, path))
    assert not storage.sign(salons.a, path).is_success
    assert storage.listing(salons.a, str(salons.mine)) == []


def test_an_administrator_writes_and_a_viewer_does_not(
    salons: Salons, storage: Storage, admin_sql: AdminSql
) -> None:
    # A is a viewer of V: refused. B (V's owner) writes there; A cannot read it.
    refused_path = new_path(salons.viewed)
    viewer = storage.put(salons.a, refused_path)
    assert by_policy(viewer), viewer.text
    assert not storage.exists(refused_path)
    ok_path = new_path(salons.viewed)
    assert storage.put(salons.b, ok_path).status_code == 200
    assert refused(storage.get(salons.a, ok_path))
    assert not storage.sign(salons.a, ok_path).is_success
    # As an administrator A may write; as an operator, not.
    admin_sql(
        "update public.business_members set role = 'administrator' "
        f"where business_id = '{salons.viewed}' and user_id = '{salons.a.id}'"
    )
    assert storage.put(salons.a, new_path(salons.viewed)).status_code == 200
    admin_sql(
        "update public.business_members set role = 'operator' "
        f"where business_id = '{salons.viewed}' and user_id = '{salons.a.id}'"
    )
    operator = storage.put(salons.a, new_path(salons.viewed))
    assert by_policy(operator), operator.text


def test_a_stranger_writes_nothing_into_another_business(
    salons: Salons, storage: Storage
) -> None:
    path = new_path(salons.mine)
    assert storage.put(salons.a, path).status_code == 200
    # B owns other businesses, none of them X.
    foreign_path = new_path(salons.mine)
    write = storage.put(salons.b, foreign_path)
    assert by_policy(write), write.text
    assert not storage.exists(foreign_path)
    assert refused(storage.get(salons.b, path))
    assert not storage.sign(salons.b, path).is_success
    assert storage.listing(salons.b, str(salons.mine)) == []
    # The positive control: B writes into B's own business.
    assert storage.put(salons.b, new_path(salons.theirs)).status_code == 200
    # And `anon` does nothing at all.
    assert refused(storage.put(None, new_path(salons.mine)))
    assert refused(storage.get(None, path))


def test_nobody_updates_or_deletes_an_object(salons: Salons, storage: Storage) -> None:
    path = new_path(salons.mine)
    assert storage.put(salons.a, path).status_code == 200
    # Not an overwrite, with or without upsert, and not by the owner who wrote it.
    assert refused(storage.put(salons.a, path))
    assert refused(storage.put(salons.a, path, upsert=True))
    overwrite = httpx.put(
        f"{storage.base}/object/{storage.bucket}/{path}",
        headers={**storage.headers(salons.a), "Content-Type": "text/plain"},
        content=b"other",
        timeout=20,
    )
    assert refused(overwrite), overwrite.text
    delete = httpx.delete(
        f"{storage.base}/object/{storage.bucket}/{path}",
        headers=storage.headers(salons.a),
        timeout=20,
    )
    assert refused(delete), delete.text
    bulk = httpx.request(
        "DELETE",
        f"{storage.base}/object/{storage.bucket}",
        headers=storage.headers(salons.a),
        json={"prefixes": [path]},
        timeout=20,
    )
    # A bulk delete answers 200 with the objects it removed: none.
    assert bulk.status_code != 200 or bulk.json() == [], bulk.text
    # Neither move nor copy: both need the right to read the source.
    for verb in ("move", "copy"):
        done = httpx.post(
            f"{storage.base}/object/{verb}",
            headers=storage.headers(salons.a),
            json={
                "bucketId": storage.bucket,
                "sourceKey": path,
                "destinationKey": new_path(salons.mine),
            },
            timeout=20,
        )
        assert refused(done), (verb, done.text)
    assert storage.exists(path)


@pytest.mark.parametrize(
    "shape",
    [
        lambda b: f"{b}/not-a-uuid",
        lambda b: f"{b}/{uuid.uuid4()}/extra",
        lambda b: f"{b}/{str(uuid.uuid4()).upper()}",
        lambda b: str(uuid.uuid4()),
        lambda b: f"{str(b).upper()}/{uuid.uuid4()}",
    ],
    ids=["not a uuid", "a third segment", "upper case", "one segment", "upper folder"],
)
def test_only_a_business_and_a_source_uuid_make_a_path(
    salons: Salons, storage: Storage, shape: Callable[[uuid.UUID], str]
) -> None:
    """Each is a key Storage itself accepts, so what refuses it is the policy's regex:
    exactly a 400 whose body says 403 (review Q7)."""
    path = shape(salons.mine)
    response = storage.put(salons.a, path)
    assert by_policy(response), (response.status_code, response.text)
    assert not storage.exists(path)


# --- the bucket's own row: the four types go in, others and a larger file do not -----


def put_with_the_adapter(
    storage: Storage, who: AuthUser, path: str, content_type: str, size: int = 12
) -> None:
    import asyncio

    asyncio.run(
        SupabaseStorage(stack_value("SUPABASE_URL")).put(
            bucket=storage.bucket,
            path=path,
            content=b"x" * size,
            content_type=content_type,
            user_token=who.token,
        )
    )


@pytest.mark.parametrize("kind", sorted(CONTENT_TYPES))
def test_the_adapter_stores_one_file_of_each_of_our_types(
    salons: Salons, storage: Storage, kind: str
) -> None:
    """Review Q3: `SupabaseStorage` against the real Storage and a bucket made from the
    migration's own row (its list of types), with a real user token. A mime string the
    bucket's list does not hold would be a 503 for every upload of that type."""
    path = new_path(salons.mine)
    put_with_the_adapter(storage, salons.a, path, CONTENT_TYPES[kind])
    assert storage.exists(path)


def test_a_type_that_is_not_ours_and_a_file_over_10_mib_are_refused_by_the_bucket(
    salons: Salons, storage: Storage
) -> None:
    for content_type, size in (("image/png", 12), ("text/plain", TEN_MIB + 1)):
        path = new_path(salons.mine)
        with pytest.raises(StorageError):
            put_with_the_adapter(storage, salons.a, path, content_type, size)
        assert not storage.exists(path)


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


def test_with_every_migration_the_documents_bucket_takes_no_upload(
    target: Target,
) -> None:
    if not t378_applied(target.database):  # `real` until the merge window
        pytest.skip(
            f"T378's migration is not on the {target.name} "
            "(declared absent in the registry)"
        )
    assert (
        target.sql(
            "select polname from pg_policy "
            "where polrelid = 'storage.objects'::regclass "
            "and polname = 'documents_objects_insert'"
        )
        == []
    )
