"""T207 step 1, criterion 1: the address the owner gives, each refusal and each accepted
spelling. Pure, no network."""

import pytest
from aibos_api.modules.sources.website import AddressInvalid, normalize_address


@pytest.mark.parametrize(
    ("typed", "url", "host"),
    [
        ("dana-salon.co.il", "https://dana-salon.co.il/", "dana-salon.co.il"),
        (
            "  https://Dana-Salon.co.il  ",
            "https://dana-salon.co.il/",
            "dana-salon.co.il",
        ),
        (
            "www.dana-salon.co.il/",
            "https://www.dana-salon.co.il/",
            "www.dana-salon.co.il",
        ),
        (
            "http://dana.example/about?x=1#team",
            "http://dana.example/about?x=1",
            "dana.example",
        ),
        ("https://dana.example.", "https://dana.example/", "dana.example"),
        ("דנה.co.il", "https://xn--7dbc9a.co.il/", "xn--7dbc9a.co.il"),
        (
            "https://dana.example/שירותים",
            "https://dana.example/%D7%A9%D7%99%D7%A8%D7%95%D7%AA%D7%99%D7%9D",
            "dana.example",
        ),
        ("HTTPS://dana.example/a%20b", "https://dana.example/a%20b", "dana.example"),
    ],
)
def test_accepted_spellings(typed: str, url: str, host: str) -> None:
    address = normalize_address(typed)
    assert (address.url, address.host) == (url, host)


@pytest.mark.parametrize(
    "typed",
    [
        "",
        "   ",
        "ftp://dana.example",
        "javascript:alert(1)",
        "mailto:a@dana.example",
        "file:///etc/passwd",
        "https://user@dana.example",
        "https://user:pw@dana.example",
        "https://dana.example:8080",
        "https://dana.example:443/",
        "dana.example:80",
        "dana",  # a single label
        "https://intranet/",
        "localhost",
        "http://localhost/",
        "http://sub.localhost/",
        "printer.local",
        "db.internal",
        "router.home.arpa",
        "127.0.0.1",
        "127.1",
        "2130706433",
        "0x7f.0.0.1",
        "0177.0.0.1",
        "169.254.169.254",
        "http://169.254.169.254/latest/meta-data",
        "[::1]",
        "http://[::1]/",
        "http://[::ffff:127.0.0.1]/",
        "1.2.3.4",
        "dana.example\\@evil.example",
        "dana example.com",
        "dana_salon.example.com",
        "-dana.example.com",
        "https://" + "a" * 64 + ".example.com",
        "https://dana.example/" + "a" * 2_000,
    ],
)
def test_refused_with_one_code(typed: str) -> None:
    with pytest.raises(AddressInvalid) as refused:
        normalize_address(typed)
    assert refused.value.code == "address_invalid"
    assert typed.strip() not in str(refused.value) or typed.strip() == ""


def test_the_cap_counts_the_address_once_quoted() -> None:
    """C4: 400 Hebrew letters are 800 characters typed and 2,400 once quoted, which is
    what `knowledge_sources.address` stores and its check refuses."""
    typed = "dana.co.il/" + "א" * 400
    assert len(typed) < 2_000
    with pytest.raises(AddressInvalid) as refused:
        normalize_address(typed)
    assert refused.value.reason == "too_long"
    assert len(normalize_address("dana.co.il/" + "א" * 150).url) <= 2_000
