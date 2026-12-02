"""Conservative URL validation for user-configured monitoring targets.

StackSentry Core is intended for trusted, self-hosted operators. This validation
reduces common SSRF risks, but DNS is checked before the request rather than
pinned to the connection socket. Do not expose this early release to untrusted
users; connection-level DNS pinning belongs in the hardened server release.
"""

from __future__ import annotations

import ipaddress
import socket
from urllib.parse import urljoin, urlsplit


class UnsafeTargetError(ValueError):
    """Raised when a monitor target is not safe to request."""


def _is_public_address(value: str) -> bool:
    address = ipaddress.ip_address(value.split("%", maxsplit=1)[0])
    return address.is_global


def validate_target_url(url: str) -> str:
    """Validate an HTTP(S) URL and reject private, local, or special-use hosts."""
    if not url or len(url) > 2048:
        raise UnsafeTargetError("URL must contain between 1 and 2048 characters")

    try:
        parsed = urlsplit(url)
        port = parsed.port
    except ValueError as exc:
        raise UnsafeTargetError(f"Invalid URL: {exc}") from exc

    if parsed.scheme.lower() not in {"http", "https"}:
        raise UnsafeTargetError("Only http:// and https:// URLs are supported")
    if not parsed.hostname:
        raise UnsafeTargetError("URL must include a hostname")
    if parsed.username is not None or parsed.password is not None:
        raise UnsafeTargetError("URLs containing credentials are not allowed")
    if parsed.fragment:
        url = url.split("#", maxsplit=1)[0]
        parsed = urlsplit(url)

    hostname = parsed.hostname.rstrip(".").lower()
    if hostname == "localhost" or hostname.endswith(".localhost"):
        raise UnsafeTargetError("Localhost targets are not allowed")

    try:
        literal = ipaddress.ip_address(hostname)
    except ValueError:
        literal = None

    if literal is not None:
        if not literal.is_global:
            raise UnsafeTargetError("Private or special-use IP addresses are not allowed")
    else:
        try:
            service_port = port or (443 if parsed.scheme == "https" else 80)
            records = socket.getaddrinfo(hostname, service_port)
        except socket.gaierror as exc:
            raise UnsafeTargetError(f"Could not resolve hostname: {exc}") from exc
        addresses = {record[4][0] for record in records}
        if not addresses:
            raise UnsafeTargetError("Hostname did not resolve to an IP address")
        if any(not _is_public_address(address) for address in addresses):
            raise UnsafeTargetError("Hostname resolves to a private or special-use address")

    return url


def validate_redirect(base_url: str, location: str) -> str:
    """Resolve and validate a redirect target before following it."""
    return validate_target_url(urljoin(base_url, location))
