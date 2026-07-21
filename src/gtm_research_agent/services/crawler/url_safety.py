"""Validation for URLs fetched from the public internet."""

from __future__ import annotations

import ipaddress
import socket
from collections.abc import Callable, Iterable
from urllib.parse import urlsplit, urlunsplit

import httpx

from gtm_research_agent.core.exceptions import UnsafeURLError

Resolver = Callable[[str], Iterable[str]]


def resolve_hostname(hostname: str) -> Iterable[str]:
    """Resolve all stream-capable addresses for a hostname."""
    results = socket.getaddrinfo(hostname, None, type=socket.SOCK_STREAM)
    return {result[4][0] for result in results}


def validate_public_http_url(url: str, *, resolver: Resolver | None = None) -> str:
    """Return a normalized URL whose host resolves only to public addresses."""
    resolver = resolver or resolve_hostname
    value = url.strip()
    try:
        parsed = urlsplit(value)
        hostname = parsed.hostname
        port = parsed.port
    except ValueError as exc:
        raise UnsafeURLError(f"Invalid URL: {exc}", url=value) from exc

    scheme = parsed.scheme.lower()
    if scheme not in {"http", "https"}:
        raise UnsafeURLError("URL scheme must be http or https", url=value)
    if not hostname:
        raise UnsafeURLError("URL hostname is required", url=value)
    if parsed.username is not None or parsed.password is not None:
        raise UnsafeURLError("URL credentials are not allowed", url=value)

    hostname = hostname.rstrip(".").lower()
    if hostname == "localhost" or hostname.endswith(".localhost"):
        raise UnsafeURLError("Localhost URLs are not allowed", url=value)

    try:
        literal = ipaddress.ip_address(hostname)
    except ValueError:
        try:
            addresses = list(resolver(hostname))
        except (OSError, socket.gaierror) as exc:
            raise UnsafeURLError(f"URL hostname could not be resolved: {hostname}", url=value) from exc
        if not addresses:
            raise UnsafeURLError(f"URL hostname did not resolve: {hostname}", url=value)
    else:
        addresses = [str(literal)]

    for address in addresses:
        try:
            parsed_address = ipaddress.ip_address(address)
        except ValueError as exc:
            raise UnsafeURLError(
                f"URL hostname resolved to an invalid IP address: {address}",
                url=value,
            ) from exc
        if not parsed_address.is_global:
            raise UnsafeURLError(
                f"URL hostname resolves to a non-public IP address: {parsed_address}",
                url=value,
            )

    normalized_host = f"[{hostname}]" if ":" in hostname else hostname
    if port is not None:
        normalized_host = f"{normalized_host}:{port}"
    return urlunsplit((scheme, normalized_host, parsed.path, parsed.query, ""))


def resolver_for_client(client: httpx.Client | None, resolver: Resolver | None) -> Resolver:
    """Choose an injected resolver, avoiding DNS for HTTPX mock transports."""
    if resolver is not None:
        return resolver
    if client is not None and isinstance(client._transport, httpx.MockTransport):
        return _mock_public_resolver
    return resolve_hostname


def _mock_public_resolver(_hostname: str) -> Iterable[str]:
    return ("93.184.216.34",)
