"""The two S3 servers the storage contract runs against (T378): Versity S3 Gateway (the
one `make up` runs) and Garage (a second, independent one, tests only), each started for
one test module and removed after it.

The images are the digests of `scripts/storage-images.txt`, the one list. Each server
listens on a free port of 127.0.0.1 and has keys made for this run only, handed over in
the environment, in a request's body or by the server itself, never on a command line.
Its data sits in the container's own anonymous volumes, removed with it, also after a
failure, Ctrl-C or SIGTERM (only a SIGKILL leaves one behind, named `aibos_s3test_*`).

No Docker, or an image that is neither here nor pullable, raises `S3ServerUnavailable`.
The caller fails the run with it: nothing here ever skips.
"""

import atexit
import contextlib
import json
import os
import secrets
import signal
import subprocess
import tempfile
import threading
import time
from collections.abc import Iterator
from dataclasses import dataclass, field
from pathlib import Path
from types import FrameType

import httpx
from botocore.auth import S3SigV4Auth  # type: ignore[import-untyped]
from botocore.awsrequest import AWSRequest  # type: ignore[import-untyped]
from botocore.credentials import Credentials  # type: ignore[import-untyped]

IMAGES_FILE = Path(__file__).resolve().parents[2] / "scripts" / "storage-images.txt"
REGION = "us-east-1"
BUCKET = "documents"
PREFIX = "aibos_s3test_"
_PULL_SECONDS = 600.0
_READY_SECONDS = 60.0

_GARAGE_CONFIG = f"""\
metadata_dir = "/var/lib/garage/meta"
data_dir = "/var/lib/garage/data"
db_engine = "sqlite"
replication_factor = 1
rpc_bind_addr = "127.0.0.1:3901"
rpc_public_addr = "127.0.0.1:3901"

[s3_api]
s3_region = "{REGION}"
api_bind_addr = "0.0.0.0:3900"
"""


class S3ServerUnavailable(RuntimeError):
    """The server could not be had. The text says what to do."""


@dataclass(frozen=True)
class S3Server:
    endpoint_url: str
    # The API's pair and the worker's pair.
    upload_key_id: str = field(repr=False)
    upload_key_secret: str = field(repr=False)
    read_key_id: str = field(repr=False)
    read_key_secret: str = field(repr=False)
    region: str = REGION
    bucket: str = BUCKET


def image_references(name: str) -> list[str]:
    """The references of one image of the list, the one to try first in front."""
    for line in IMAGES_FILE.read_text(encoding="utf-8").splitlines():
        words = line.split()
        if words and words[0] == name:
            return words[1:]
    raise S3ServerUnavailable(f"{IMAGES_FILE.name} names no image {name!r}")


def _docker(
    *arguments: str, env: dict[str, str] | None = None, seconds: float = 60.0
) -> subprocess.CompletedProcess[str]:
    try:
        return subprocess.run(
            ["docker", *arguments],
            capture_output=True,
            text=True,
            timeout=seconds,
            env={**os.environ, **(env or {})},
            check=False,
        )
    except FileNotFoundError:
        raise S3ServerUnavailable(
            "Docker is not installed, and the storage tests start real servers."
        ) from None
    except subprocess.TimeoutExpired:
        raise S3ServerUnavailable(
            f"docker {arguments[0]} did not end in {seconds:.0f} s"
        ) from None


def _run(*arguments: str) -> str:
    done = _docker(*arguments)
    if done.returncode != 0:
        # The subcommand only: what it printed can hold a key.
        raise S3ServerUnavailable(
            f"docker {arguments[0]} failed ({done.returncode}) for a storage server"
        )
    return done.stdout


def image(name: str) -> str:
    """A reference of the list that is on this machine, pulled if none is."""
    if _docker("info", "--format", "{{.ServerVersion}}").returncode != 0:
        raise S3ServerUnavailable(
            "Docker does not answer. Start it (on a cloud machine: sh "
            "scripts/cloud-setup.sh); the storage tests start real servers."
        )
    references = image_references(name)
    # CI loads the images from its cache under a local tag: `docker load` may drop the
    # digest (`storage_image_tag` in scripts/storage.sh writes the same name).
    digest = references[0].rpartition("@sha256:")[2]
    for reference in (*references, f"aibos-storage-image:sha256-{digest}"):
        if _docker("image", "inspect", reference).returncode == 0:
            return reference
    failure = ""
    for reference in references:
        pulled = _docker("pull", "--quiet", reference, seconds=_PULL_SECONDS)
        if pulled.returncode == 0:
            return reference
        failure = pulled.stderr.strip().splitlines()[-1] if pulled.stderr else ""
    raise S3ServerUnavailable(
        f"the {name!r} image of {IMAGES_FILE.name} is not here and could not be "
        f"pulled: {failure}"
    )


@contextlib.contextmanager
def _container(
    reference: str,
    port: int,
    *,
    env: dict[str, str],
    options: tuple[str, ...],
    command: tuple[str, ...] = (),
) -> Iterator[tuple[str, str]]:
    """A container of `reference` and its address on a free loopback port. `env` values
    go by the docker client's environment: the command line holds their names only."""
    name = f"{PREFIX}{secrets.token_hex(8)}"

    def remove() -> None:
        _docker("rm", "--force", "--volumes", name)

    def interrupted(_signal: int, _frame: FrameType | None) -> None:
        raise KeyboardInterrupt

    previous = None
    if threading.current_thread() is threading.main_thread():
        previous = signal.signal(signal.SIGTERM, interrupted)
    atexit.register(remove)
    try:
        started = _docker(
            "run",
            "--detach",
            "--rm",
            "--name",
            name,
            "--publish",
            f"127.0.0.1::{port}",
            *(word for key in env for word in ("--env", key)),
            *options,
            reference,
            *command,
            env=env,
        )
        if started.returncode != 0:
            raise S3ServerUnavailable(
                f"docker run failed for a storage server: {started.stderr.strip()}"
            )
        address = _run("port", name, f"{port}/tcp").splitlines()[0]
        endpoint = f"http://{address}"
        _wait_for(endpoint)
        yield name, endpoint
    finally:
        remove()
        atexit.unregister(remove)
        if previous is not None:
            signal.signal(signal.SIGTERM, previous)


def _wait_for(endpoint: str) -> None:
    """Until the server answers anything at all."""
    deadline = time.monotonic() + _READY_SECONDS
    while True:
        try:
            httpx.get(endpoint, timeout=2, trust_env=False)
            return
        except httpx.HTTPError:
            if time.monotonic() > deadline:
                raise S3ServerUnavailable(
                    f"a storage server did not answer in {_READY_SECONDS:.0f} s"
                ) from None
            time.sleep(0.1)


def _signed_call(root: Credentials, method: str, url: str, body: bytes = b"") -> None:
    request = AWSRequest(method=method, url=url, data=body)
    S3SigV4Auth(root, "s3", REGION).add_auth(request)
    answer = httpx.request(
        method,
        url,
        headers=dict(request.headers.items()),
        content=body,
        timeout=20,
        trust_env=False,
    )
    if not answer.is_success:
        raise S3ServerUnavailable(
            f"setting up a storage server: {method} answered {answer.status_code}"
        )


@contextlib.contextmanager
def versity() -> Iterator[S3Server]:
    """As the local server is: the API's key may only write, the worker's only read and
    delete."""
    reference = image("local")
    root_id, root_secret = f"root{secrets.token_hex(8)}", secrets.token_hex(24)
    server = S3Server(
        endpoint_url="",
        upload_key_id=f"up{secrets.token_hex(8)}",
        upload_key_secret=secrets.token_hex(24),
        read_key_id=f"rd{secrets.token_hex(8)}",
        read_key_secret=secrets.token_hex(24),
    )
    with _container(
        reference,
        7070,
        env={"ROOT_ACCESS_KEY": root_id, "ROOT_SECRET_KEY": root_secret},
        options=("--volume", "/data", "--volume", "/iam"),
        command=("--port", ":7070", "--iam-dir", "/iam", "posix", "/data"),
    ) as (_, endpoint):
        root = Credentials(root_id, root_secret)
        _signed_call(root, "PUT", f"{endpoint}/{BUCKET}")
        for key_id, key_secret in (
            (server.upload_key_id, server.upload_key_secret),
            (server.read_key_id, server.read_key_secret),
        ):
            account = (
                f"<Account><Access>{key_id}</Access><Secret>{key_secret}</Secret>"
                "<Role>user</Role></Account>"
            )
            _signed_call(root, "PATCH", f"{endpoint}/create-user", account.encode())
        policy = {
            "Version": "2012-10-17",
            "Statement": [
                {
                    "Effect": "Allow",
                    "Principal": {"AWS": [key_id]},
                    "Action": actions,
                    "Resource": [f"arn:aws:s3:::{BUCKET}/*"],
                }
                for key_id, actions in (
                    (server.upload_key_id, ["s3:PutObject"]),
                    (server.read_key_id, ["s3:GetObject", "s3:DeleteObject"]),
                )
            ],
        }
        _signed_call(
            root, "PUT", f"{endpoint}/{BUCKET}?policy", json.dumps(policy).encode()
        )
        yield S3Server(**{**server.__dict__, "endpoint_url": endpoint})


def _garage_key(name: str, key_name: str) -> tuple[str, str]:
    """The server makes the key and prints it."""
    printed = _run("exec", name, "/garage", "key", "create", key_name)
    lines = (line.partition(":") for line in printed.splitlines())
    values = {label.strip(): value.strip() for label, _, value in lines}
    return values["Key ID"], values["Secret key"]


@contextlib.contextmanager
def garage() -> Iterator[S3Server]:
    """Garage has no bucket policy: a key may read, or write (which deletes too)."""
    reference = image("second")
    with tempfile.TemporaryDirectory(prefix=PREFIX) as directory:
        config = Path(directory) / "garage.toml"
        config.write_text(_GARAGE_CONFIG, encoding="utf-8")
        config.chmod(0o644)
        with _container(
            reference,
            3900,
            env={"GARAGE_RPC_SECRET": secrets.token_hex(32)},
            options=(
                "--volume",
                f"{config}:/etc/garage.toml:ro",
                "--volume",
                "/var/lib/garage",
            ),
        ) as (name, endpoint):
            deadline = time.monotonic() + _READY_SECONDS
            while (node := _docker("exec", name, "/garage", "node", "id")).returncode:
                if time.monotonic() > deadline:
                    raise S3ServerUnavailable("Garage did not give its node id")
                time.sleep(0.1)
            node_id = node.stdout.strip().split("@")[0]
            garage_cli = ("exec", name, "/garage")
            _run(*garage_cli, "layout", "assign", "-z", "dc1", "-c", "1G", node_id)
            _run(*garage_cli, "layout", "apply", "--version", "1")
            _run(*garage_cli, "bucket", "create", BUCKET)
            upload_id, upload_secret = _garage_key(name, "upload")
            read_id, read_secret = _garage_key(name, "read")
            for key_id, rights in (
                (upload_id, ("--write",)),
                (read_id, ("--read", "--write")),
            ):
                _run(*garage_cli, "bucket", "allow", *rights, BUCKET, "--key", key_id)
            yield S3Server(
                endpoint_url=endpoint,
                upload_key_id=upload_id,
                upload_key_secret=upload_secret,
                read_key_id=read_id,
                read_key_secret=read_secret,
            )
