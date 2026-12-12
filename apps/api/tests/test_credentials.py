"""Connection credentials at rest (T303 criterion 1, ADR-033).

A secret is sealed with AES-256-GCM under the machine's key; the associated data
binds it to its business, its connection and its purpose, so a ciphertext copied to
another row does not open. The current key seals and opens; a previous key only opens.
A missing key is `not_configured`; a ciphertext that no configured key and binding
opens is `unreadable`. No key, plaintext, nonce or ciphertext ever reaches an
exception's text or a repr. Every key here is generated for the test; none is
committed.
"""

import base64
import secrets
import uuid
from pathlib import Path

import pytest
from aibos_api.core.credentials import (
    CredentialBinding,
    CredentialKeyring,
    CredentialsNotConfigured,
    CredentialUnreadable,
    InvalidCredentialsKey,
    SealedCredential,
    parse_credentials_key,
)
from aibos_api.core.settings import Settings, load_settings
from pydantic import SecretStr, ValidationError

DB_LINE = "DATABASE_URL=postgresql://aibos_api:pw@127.0.0.1:54322/postgres\n"
PURPOSE = "google_calendar.refresh_token"
SECRET = "1//refresh-token-" + secrets.token_urlsafe(24)


def key_material() -> str:
    return base64.urlsafe_b64encode(secrets.token_bytes(32)).decode().rstrip("=")


def entry(key_id: str) -> str:
    return f"{key_id}:{key_material()}"


def keyring(value: str) -> CredentialKeyring:
    return CredentialKeyring.from_setting(SecretStr(value))


def binding(
    business: uuid.UUID | None = None,
    connection: uuid.UUID | None = None,
    purpose: str = PURPOSE,
) -> CredentialBinding:
    return CredentialBinding(
        business_id=business or uuid.uuid4(),
        connection_id=connection or uuid.uuid4(),
        purpose=purpose,
    )


def test_a_sealed_secret_is_ciphertext_and_opens_with_its_key_and_binding() -> None:
    ring = keyring(entry("k1"))
    where = binding()
    sealed = ring.seal(where, SECRET)
    assert sealed.key_id == "k1"
    assert len(sealed.nonce) == 12
    assert SECRET.encode() not in sealed.ciphertext
    assert len(sealed.ciphertext) == len(SECRET.encode()) + 16  # the GCM tag
    assert ring.open(where, sealed).get_secret_value() == SECRET


def test_two_seals_of_one_secret_never_share_a_nonce() -> None:
    ring = keyring(entry("k1"))
    where = binding()
    first, second = ring.seal(where, SECRET), ring.seal(where, SECRET)
    assert first.nonce != second.nonce
    assert first.ciphertext != second.ciphertext


@pytest.mark.parametrize("moved", ["business", "connection", "purpose"])
def test_a_ciphertext_moved_to_another_row_does_not_open(moved: str) -> None:
    ring = keyring(entry("k1"))
    where = binding()
    sealed = ring.seal(where, SECRET)
    elsewhere = CredentialBinding(
        business_id=uuid.uuid4() if moved == "business" else where.business_id,
        connection_id=uuid.uuid4() if moved == "connection" else where.connection_id,
        purpose="google_calendar.pkce_verifier" if moved == "purpose" else PURPOSE,
    )
    with pytest.raises(CredentialUnreadable) as refused:
        ring.open(elsewhere, sealed)
    assert refused.value.code == "unreadable"


def test_the_associated_data_is_the_canonical_text_of_the_adr() -> None:
    business = uuid.UUID("6F1D2C9E-0000-4000-8000-00000000000A")
    connection = uuid.UUID("00000000-0000-4000-8000-0000000000B1")
    assert binding(business, connection).associated_data() == (
        b"aibos-credential/v1|6f1d2c9e-0000-4000-8000-00000000000a|"
        b"00000000-0000-4000-8000-0000000000b1|google_calendar.refresh_token"
    )


def test_a_tampered_ciphertext_or_nonce_does_not_open() -> None:
    ring = keyring(entry("k1"))
    where = binding()
    sealed = ring.seal(where, SECRET)
    flipped = bytes([sealed.ciphertext[0] ^ 1]) + sealed.ciphertext[1:]
    for broken in (
        SealedCredential(sealed.key_id, sealed.nonce, flipped),
        SealedCredential(sealed.key_id, secrets.token_bytes(12), sealed.ciphertext),
        SealedCredential(sealed.key_id, sealed.nonce[:8], sealed.ciphertext),
    ):
        with pytest.raises(CredentialUnreadable):
            ring.open(where, broken)


def test_the_previous_key_still_opens_and_the_current_one_seals() -> None:
    old = entry("k-old")
    where = binding()
    sealed_before = keyring(old).seal(where, SECRET)
    rotated = keyring(f"{entry('k-new')},{old}")
    assert rotated.open(where, sealed_before).get_secret_value() == SECRET
    assert rotated.seal(where, SECRET).key_id == "k-new"


def test_a_key_that_is_not_configured_or_wrong_is_unreadable() -> None:
    where = binding()
    sealed = keyring(entry("k1")).seal(where, SECRET)
    # Another machine's key under the same id: the tag fails.
    with pytest.raises(CredentialUnreadable):
        keyring(entry("k1")).open(where, sealed)
    # A key id this machine does not hold (dropped after a rotation).
    with pytest.raises(CredentialUnreadable):
        keyring(entry("k2")).open(where, sealed)


def test_no_key_is_not_configured_for_sealing_and_opening() -> None:
    ring = keyring("")
    assert not ring.configured
    where = binding()
    with pytest.raises(CredentialsNotConfigured) as refused:
        ring.seal(where, SECRET)
    assert refused.value.code == "not_configured"
    sealed = keyring(entry("k1")).seal(where, SECRET)
    with pytest.raises(CredentialsNotConfigured):
        ring.open(where, sealed)


def test_an_empty_secret_or_a_bad_purpose_is_refused_before_sealing() -> None:
    ring = keyring(entry("k1"))
    with pytest.raises(ValueError):
        ring.seal(binding(), "")
    for purpose in ("", "refresh_token", "Google.token", "a.b|c", "a." + "b" * 80):
        with pytest.raises(ValueError):
            binding(purpose=purpose)


@pytest.mark.parametrize(
    "value",
    [
        "k1",  # no key
        "k1:",  # empty key
        "k1:short",  # not 32 bytes
        f"k1:{key_material()}x",  # 33 bytes and change
        f":{key_material()}",  # no id
        f"k 1:{key_material()}",  # an id outside the alphabet
        f"k1:{key_material()[:-1]}+",  # standard base64, not base64url
        f"{entry('k1')},{entry('k1')[:3]}",  # a second entry that does not parse
        f"{entry('k1')},{entry('k2')},{entry('k3')}",  # three keys
        f"k1:{key_material()},k1:{key_material()}",  # the same id twice
    ],
)
def test_a_key_value_that_does_not_parse_is_refused_without_its_value(
    value: str,
) -> None:
    with pytest.raises(InvalidCredentialsKey) as refused:
        parse_credentials_key(value)
    assert value not in str(refused.value)
    for part in value.replace(",", ":").split(":"):
        if len(part) > 8:
            assert part not in str(refused.value)


def test_padding_is_accepted_on_the_key() -> None:
    material = base64.urlsafe_b64encode(secrets.token_bytes(32)).decode()
    assert material.endswith("=")
    assert keyring(f"k1:{material}").configured


def test_nothing_secret_is_in_a_str_or_repr() -> None:
    value = entry("k1")
    material = value.split(":", 1)[1]
    ring = keyring(value)
    where = binding()
    sealed = ring.seal(where, SECRET)
    opened = ring.open(where, sealed)
    shown = " ".join(
        [str(ring), repr(ring), str(sealed), repr(sealed), str(opened), repr(opened)]
    )
    assert material not in shown
    assert SECRET not in shown
    assert sealed.ciphertext.hex() not in shown
    assert sealed.nonce.hex() not in shown
    assert repr(sealed.ciphertext) not in shown
    for error in (
        CredentialUnreadable(),
        CredentialsNotConfigured(),
        InvalidCredentialsKey(),
    ):
        assert str(error) == error.code


def test_an_unreadable_secret_raises_no_chained_cause_holding_data() -> None:
    ring = keyring(entry("k1"))
    sealed = ring.seal(binding(), SECRET)
    with pytest.raises(CredentialUnreadable) as refused:
        ring.open(binding(), sealed)
    assert refused.value.__cause__ is None
    assert refused.value.__suppress_context__


# --- the settings (ADR-033 decision 5; ADR-034 decision 1) -------------------------


def settings_from(tmp_path: Path, text: str) -> Settings:
    env_file = tmp_path / ".env"
    env_file.write_text(DB_LINE + "SUPABASE_URL=http://127.0.0.1:54321\n" + text)
    return load_settings(env_file=env_file)


def test_the_settings_read_the_key_and_refuse_one_that_does_not_parse(
    tmp_path: Path,
) -> None:
    value = entry("k1")
    loaded = settings_from(tmp_path, f"CONNECTION_CREDENTIALS_KEY={value}\n")
    assert CredentialKeyring.from_setting(loaded.connection_credentials_key).configured
    assert value.split(":", 1)[1] not in repr(loaded)
    assert not CredentialKeyring.from_setting(
        settings_from(tmp_path, "").connection_credentials_key
    ).configured
    bad = f"k1:{key_material()[:20]}"
    with pytest.raises(ValidationError) as refused:
        settings_from(tmp_path, f"CONNECTION_CREDENTIALS_KEY={bad}\n")
    assert "CONNECTION_CREDENTIALS_KEY" in str(refused.value)
    assert bad.split(":", 1)[1] not in str(refused.value)


def test_the_google_settings_have_their_defaults_and_hide_the_secret(
    tmp_path: Path,
) -> None:
    loaded = settings_from(tmp_path, "")
    assert loaded.google_oauth_client_id == ""
    assert loaded.google_oauth_client_secret.get_secret_value() == ""
    assert loaded.google_calendar_redirect_uri == (
        "http://127.0.0.1:3000/auth/google-calendar"
    )
    assert loaded.google_calendar_fake is False
    secret = "GOCSPX-" + secrets.token_urlsafe(18)
    with_values = settings_from(
        tmp_path,
        "GOOGLE_OAUTH_CLIENT_ID=123-abc.apps.googleusercontent.com\n"
        f"GOOGLE_OAUTH_CLIENT_SECRET={secret}\n",
    )
    assert with_values.google_oauth_client_id.startswith("123-abc")
    assert secret not in repr(with_values)


@pytest.mark.parametrize(
    "uri",
    [
        "ftp://127.0.0.1/auth/google-calendar",
        "127.0.0.1:3000/auth/google-calendar",
        "http://127.0.0.1:3000/auth/google-calendar#x",
        "http://127.0.0.1:3000/auth/google-calendar?x=1",
        "http://user@127.0.0.1:3000/auth/google-calendar",
    ],
)
def test_a_redirect_uri_that_is_not_a_plain_address_is_refused(
    tmp_path: Path, uri: str
) -> None:
    with pytest.raises(ValidationError, match="GOOGLE_CALENDAR_REDIRECT_URI"):
        settings_from(tmp_path, f"GOOGLE_CALENDAR_REDIRECT_URI={uri}\n")


def test_the_fake_google_needs_an_explicit_local_app_env(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.delenv("APP_ENV", raising=False)
    with pytest.raises(ValidationError, match="GOOGLE_CALENDAR_FAKE"):
        settings_from(tmp_path, "GOOGLE_CALENDAR_FAKE=1\n")
    with pytest.raises(ValidationError, match="GOOGLE_CALENDAR_FAKE"):
        settings_from(tmp_path, "GOOGLE_CALENDAR_FAKE=1\nAPP_ENV=staging\n")
    assert settings_from(
        tmp_path, "GOOGLE_CALENDAR_FAKE=1\nAPP_ENV=local\n"
    ).google_calendar_fake
