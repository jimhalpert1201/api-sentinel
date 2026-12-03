"""Outbound HTTP URL validation and SSRF protection utilities."""

import asyncio
import ipaddress
import socket
from urllib.parse import urljoin, urlparse

import httpx


class SSRFError(ValueError):
    """Raised when an outbound URL resolves to a blocked or internal network target."""


_BLOCKED_HOSTNAMES = frozenset(
    {
        "localhost",
        "localhost.localdomain",
        "ip6-localhost",
        "ip6-loopback",
        "metadata.google.internal",
    }
)

_BLOCKED_SUFFIXES = (".localhost", ".local", ".internal")


def is_disallowed_ip(ip_str: str) -> bool:
    """Return True if the IP belongs to a private, loopback, link-local, or reserved range."""
    try:
        ip = ipaddress.ip_address(ip_str)
    except ValueError:
        return True

    if isinstance(ip, ipaddress.IPv6Address) and ip.ipv4_mapped is not None:
        ip = ip.ipv4_mapped

    return (
        ip.is_private
        or ip.is_loopback
        or ip.is_link_local
        or ip.is_multicast
        or ip.is_reserved
        or ip.is_unspecified
        or not ip.is_global
    )


def validate_url_syntax_and_host(url: str, *, allow_private: bool = False) -> str:
    """
    Validate URL scheme and static hostname/literal-IP rules synchronously.
    Returns the normalized hostname.
    """
    parsed = urlparse(url)
    if parsed.scheme not in ("http", "https"):
        raise SSRFError(f"Unsupported URL scheme: {parsed.scheme or 'none'}")

    hostname = (parsed.hostname or "").rstrip(".").lower()
    if not hostname:
        raise SSRFError("URL must include a valid hostname")

    if allow_private:
        return hostname

    if hostname in _BLOCKED_HOSTNAMES or hostname.endswith(_BLOCKED_SUFFIXES):
        raise SSRFError(f"Blocked internal hostname: {hostname}")

    # Check literal IPv4 / IPv6 addresses immediately without DNS
    try:
        ipaddress.ip_address(hostname)
    except ValueError:
        pass
    else:
        if is_disallowed_ip(hostname):
            raise SSRFError(f"Blocked non-public IP target: {hostname}")

    return hostname


async def validate_outbound_url(url: str, *, allow_private: bool = False) -> None:
    """
    Validate URL scheme, literal hostnames/IPs, and DNS resolution targets
    to block SSRF against loopback, private, and link-local metadata networks.
    """
    hostname = validate_url_syntax_and_host(url, allow_private=allow_private)
    if allow_private:
        return

    # Skip DNS lookup if hostname was already verified as a public IP literal
    try:
        ipaddress.ip_address(hostname)
        return
    except ValueError:
        pass

    try:
        addr_info = await asyncio.to_thread(socket.getaddrinfo, hostname, None)
    except socket.gaierror:
        # Unresolvable hostnames cannot reach internal targets; let httpx report ConnectError
        return

    for entry in addr_info:
        sockaddr = entry[4]
        if not sockaddr:
            continue
        resolved_ip = sockaddr[0]
        # Strip IPv6 zone index if present (e.g. fe80::1%eth0)
        resolved_ip = resolved_ip.split("%", 1)[0]
        if is_disallowed_ip(resolved_ip):
            raise SSRFError(f"Hostname '{hostname}' resolves to blocked IP: {resolved_ip}")


async def request_with_ssrf_protection(
    client: httpx.AsyncClient,
    method: str,
    url: str,
    *,
    headers: dict | None = None,
    json: dict | None = None,
    max_redirects: int = 5,
    allow_private: bool = False,
) -> httpx.Response:
    """
    Execute an HTTP request while validating the initial target and every redirect hop
    against SSRF rules.
    """
    current_url = url
    current_method = method.upper()
    current_json = json

    for _ in range(max_redirects + 1):
        await validate_outbound_url(current_url, allow_private=allow_private)
        response = await client.request(
            method=current_method,
            url=current_url,
            headers=headers,
            json=current_json,
        )

        if not response.is_redirect:
            return response

        location = response.headers.get("location")
        if not location:
            return response

        current_url = urljoin(current_url, location)
        if response.status_code == 303 or (
            response.status_code in (301, 302) and current_method == "POST"
        ):
            current_method = "GET"
            current_json = None

    raise SSRFError(f"Exceeded maximum redirect hops ({max_redirects})")
