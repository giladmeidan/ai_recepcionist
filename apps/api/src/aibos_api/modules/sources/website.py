"""The address of a website the owner gives to be read (T207 step 1, KA-5). Pure: text
in, a normal address out or `AddressInvalid`.

The first of two separate checks on where a reading may go (decision 3): this one
refuses an address that cannot be a business's public site, before anything is stored.
The second is the fetch adapter's, at connect time, which looks at the addresses a name
really resolves to (`core/fetch.py`). Neither trusts the other.

What an address is: `http` or `https` (no scheme means `https`), no user or password, no
port, a DNS name with a dot whose last label is a name and not a number (so `127.1`,
`2130706433` and `0x7f.0.0.1` are refused, in every spelling an IP address has), at most
2,000 characters (typed, and again once quoted: that is what is stored).
`localhost`, `*.localhost`, `.local`, `.internal`, `.home.arpa` and a
single label are refused. An internationalised name becomes punycode."""

import re
import unicodedata
from dataclasses import dataclass
from urllib.parse import quote, urlsplit

MAX_ADDRESS_CHARACTERS = 2_000
_MAX_HOST_CHARACTERS = 253

_SCHEME = re.compile(r"^[A-Za-z][A-Za-z0-9+.-]*://")
_LABEL = re.compile(r"^[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?$")
# The last label of a real name starts with a letter (`il`, `com`, `xn--p1ai`); a number
# in that place is how an IP address is spelled in `127.1`, `0x7f.1` and `1.2.3.4`.
_TOP_LABEL = re.compile(r"^[a-z][a-z0-9-]*$")
_NOT_ALLOWED = re.compile(r"[\x00-\x20\x7f\\]")
# Characters left as they are in a path or a query when a non-ASCII character is
# percent-encoded; `%` stays so an escape already there is not escaped twice.
_URL_SAFE = "/%:@!$&'()*+,;=-._~?"

_REFUSED_SUFFIXES = (".localhost", ".local", ".internal", ".home.arpa")


class AddressInvalid(ValueError):
    """The address cannot be read as a business's public website. The code the owner
    sees is always `address_invalid`; `reason` is for developers and tests and never
    holds the address."""

    code = "address_invalid"

    def __init__(self, reason: str) -> None:
        super().__init__(reason)
        self.reason = reason


@dataclass(frozen=True)
class WebsiteAddress:
    url: str  # `https://host/path?query`, fragment dropped, host in punycode
    host: str  # lower case, punycode, no trailing dot; `www.` kept if given
    scheme: str  # `http` or `https`


def normalize_host(raw: str) -> str:
    """A DNS name as the rules above want it: lower case, punycode, no trailing dot.
    Raises `AddressInvalid`. Also used for the host of a link found on a page."""
    host = unicodedata.normalize("NFKC", raw).strip().rstrip(".")
    if not host:
        raise AddressInvalid("host_empty")
    try:
        host = host.encode("idna").decode("ascii").lower()
    except UnicodeError:
        raise AddressInvalid("host_not_a_name") from None
    if len(host) > _MAX_HOST_CHARACTERS:
        raise AddressInvalid("host_too_long")
    labels = host.split(".")
    if len(labels) < 2:
        raise AddressInvalid("host_single_label")
    if not all(_LABEL.match(label) for label in labels):
        raise AddressInvalid("host_not_a_name")
    if not _TOP_LABEL.match(labels[-1]):
        raise AddressInvalid("host_is_a_number")
    if host == "localhost" or host.endswith(_REFUSED_SUFFIXES):
        raise AddressInvalid("host_is_local")
    return host


def normalize_address(raw: str) -> WebsiteAddress:
    """The address the owner typed, made normal, or `AddressInvalid`."""
    text = raw.strip()
    if not text:
        raise AddressInvalid("empty")
    if len(text) > MAX_ADDRESS_CHARACTERS:
        raise AddressInvalid("too_long")
    if _NOT_ALLOWED.search(text):
        raise AddressInvalid("characters")
    if not _SCHEME.match(text):
        text = f"https://{text}"
    try:
        parts = urlsplit(text)
    except ValueError:
        raise AddressInvalid("unreadable") from None
    scheme = parts.scheme.lower()
    if scheme not in ("http", "https"):
        raise AddressInvalid("scheme")
    netloc = parts.netloc
    if "@" in netloc:
        raise AddressInvalid("user_info")
    if netloc.startswith("["):
        raise AddressInvalid("host_is_a_number")  # an IPv6 literal
    if ":" in netloc:
        raise AddressInvalid("port")
    host = normalize_host(netloc)
    path = quote(parts.path or "/", safe=_URL_SAFE)
    query = f"?{quote(parts.query, safe=_URL_SAFE)}" if parts.query else ""
    url = f"{scheme}://{host}{path}{query}"
    if len(url) > MAX_ADDRESS_CHARACTERS:  # after quoting: what is stored
        raise AddressInvalid("too_long")
    return WebsiteAddress(url=url, host=host, scheme=scheme)
