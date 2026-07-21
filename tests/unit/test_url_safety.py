import pytest

from gtm_research_agent.core.exceptions import UnsafeURLError
from gtm_research_agent.services.crawler.url_safety import validate_public_http_url


@pytest.mark.parametrize(
    "url",
    [
        "http://127.0.0.1/admin",
        "http://10.0.0.1/admin",
        "http://169.254.169.254/latest/meta-data",
        "http://[::1]/admin",
        "http://[fc00::1]/admin",
        "http://[fe80::1]/admin",
    ],
)
def test_rejects_non_public_ip_literals(url):
    with pytest.raises(UnsafeURLError, match="non-public"):
        validate_public_http_url(url)


@pytest.mark.parametrize(
    "url",
    [
        "http://localhost",
        "https://api.localhost/data",
        "https://user:secret@example.com",
        "ftp://example.com/file",
    ],
)
def test_rejects_unsafe_url_forms(url):
    with pytest.raises(UnsafeURLError):
        validate_public_http_url(url, resolver=lambda _host: ["93.184.216.34"])


def test_rejects_hostname_resolving_to_private_address():
    with pytest.raises(UnsafeURLError, match="non-public"):
        validate_public_http_url(
            "https://example.com",
            resolver=lambda _host: ["192.168.1.10"],
        )


def test_rejects_mixed_public_and_private_dns_results():
    with pytest.raises(UnsafeURLError, match="non-public"):
        validate_public_http_url(
            "https://example.com",
            resolver=lambda _host: ["93.184.216.34", "10.0.0.5"],
        )


def test_accepts_and_normalizes_public_hostname():
    result = validate_public_http_url(
        " HTTPS://EXAMPLE.COM./path?q=1#fragment ",
        resolver=lambda _host: ["93.184.216.34", "2606:4700:4700::1111"],
    )

    assert result == "https://example.com/path?q=1"
