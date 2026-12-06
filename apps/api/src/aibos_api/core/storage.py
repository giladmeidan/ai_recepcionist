"""`StoragePort`: how application code keeps a file (T206, KA-4, ADR-026).

Supabase Storage is reached only through this port, and only WITH THE CALLER'S OWN TOKEN
(invariant 3): the adapter forwards the access token the API has just verified, so the
policies on `storage.objects` decide, exactly as Row-Level Security decides for a table.
No service key exists in this process, and the adapter refuses a token whose `role`
claim
is not `authenticated` before any request is made. Nothing here reads a file back: the
originals are for a later task (a signed address, KA-9).

The fake keeps objects in memory and records which token each call carried, so a test
can
say "the caller's own token was used" and "Storage was not touched".
"""

import logging
from dataclasses import dataclass, field
from datetime import datetime
from typing import Protocol
from urllib.parse import quote

import httpx
import jwt

_log = logging.getLogger("aibos_api.storage")

# Storage's own bound for one object is the bucket's (10 MiB); this is the wait for the
# whole request, connect included being shorter.
REQUEST_TIMEOUT_SECONDS = 20.0
CONNECT_TIMEOUT_SECONDS = 3.0
_STORAGE_PATH = "/storage/v1/object"
# A token of the signed-in user: nothing else is ever sent to Storage.
_USER_ROLE = "authenticated"


class StorageError(Exception):
    """Base of what the port raises on purpose. No message holds a token, a path's
    owner or a file's name."""


class StorageUnavailable(StorageError):
    """Storage did not take the file: unreachable, too slow, or an error of its own. The
    caller may try again; nothing was kept."""


class StorageRefused(StorageError):
    """Storage refused the file for this caller: the policy said no, the object is there
    already, or the token is not a user's. The API checks the role first, so reaching
    this
    is a bug or a race, never a normal answer."""


class StoragePort(Protocol):
    async def put(
        self,
        *,
        bucket: str,
        path: str,
        content: bytes,
        content_type: str,
        user_token: str,
    ) -> None:
        """Store `content` at `bucket`/`path`, as the user `user_token` belongs to.
        Never
        overwrites. Raises `StorageUnavailable` or `StorageRefused`."""
        ...


def _check_token(user_token: str) -> None:
    """Refuse anything but a signed-in user's token, before a request is made. The
    signature was checked when the request arrived; this is the second net for a code
    path that would hand over a key of the stack."""
    try:
        claims = jwt.decode(user_token, options={"verify_signature": False})
    except jwt.PyJWTError:
        raise StorageRefused("the token is not a user's access token") from None
    if claims.get("role") != _USER_ROLE:
        raise StorageRefused("the token is not a user's access token")


def token_expired(user_token: str, now: datetime) -> bool:
    """Whether the token's own `exp` is before `now` (the signature is not looked at: it
    was checked when the request arrived). A refusal from Storage for a token that has
    run out meanwhile is the caller's to sign in again, not a bug of ours."""
    try:
        exp = jwt.decode(user_token, options={"verify_signature": False}).get("exp")
    except jwt.PyJWTError:
        return False
    return isinstance(exp, int | float) and exp <= now.timestamp()


class SupabaseStorage:
    """The adapter: one POST to the Storage API under the stack's address."""

    def __init__(
        self,
        base_url: str,
        *,
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> None:
        self._base = base_url.rstrip("/") + _STORAGE_PATH
        # Only tests pass a transport; the real one is httpx's own.
        self._transport = transport

    async def put(
        self,
        *,
        bucket: str,
        path: str,
        content: bytes,
        content_type: str,
        user_token: str,
    ) -> None:
        _check_token(user_token)
        url = f"{self._base}/{quote(bucket, safe='')}/{quote(path, safe='/')}"
        headers = {
            "Authorization": f"Bearer {user_token}",
            "Content-Type": content_type,
            "x-upsert": "false",
        }
        failure: str | None = None
        status = 0
        try:
            async with httpx.AsyncClient(
                transport=self._transport,
                timeout=httpx.Timeout(
                    REQUEST_TIMEOUT_SECONDS, connect=CONNECT_TIMEOUT_SECONDS
                ),
                follow_redirects=False,
            ) as client:
                response = await client.post(url, content=content, headers=headers)
            status = response.status_code
            refused = _refused(response)
        except httpx.HTTPError as error:
            # The class only: an httpx message can hold the address.
            failure = type(error).__name__
            refused = False
        if failure is not None:
            _log.warning("storage unreachable", extra={"fields": {"error": failure}})
            raise StorageUnavailable("Storage could not be reached") from None
        if 200 <= status < 300:
            return
        if refused:
            raise StorageRefused("Storage refused the file for this caller")
        _log.warning("storage error", extra={"fields": {"status": status}})
        raise StorageUnavailable("Storage could not take the file")


def _refused(response: httpx.Response) -> bool:
    """A refusal, not an outage: 401 and 403, a 409 (the object is there), and Storage's
    own 400 whose body says 403 or 409 (it answers a policy refusal that way)."""
    if response.status_code in (401, 403, 409):
        return True
    if response.status_code != 400:
        return False
    try:
        body = response.json()
    except ValueError:
        return False
    return isinstance(body, dict) and str(body.get("statusCode")) in (
        "401",
        "403",
        "409",
    )


@dataclass
class FakeStorage:
    """Storage in memory, for tests. `objects` maps `(bucket, path)` to the bytes;
    `calls` records `(user_token, bucket, path, size)` of every attempt, a failed one
    too. `failure` is raised by the next and every later `put` until it is cleared."""

    objects: dict[tuple[str, str], bytes] = field(default_factory=dict)
    calls: list[tuple[str, str, str, int]] = field(default_factory=list)
    failure: StorageError | None = None

    async def put(
        self,
        *,
        bucket: str,
        path: str,
        content: bytes,
        content_type: str,
        user_token: str,
    ) -> None:
        self.calls.append((user_token, bucket, path, len(content)))
        if self.failure is not None:
            raise self.failure
        if (bucket, path) in self.objects:
            raise StorageRefused("Storage refused the file for this caller")
        self.objects[(bucket, path)] = content
