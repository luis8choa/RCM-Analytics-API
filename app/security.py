"""Webhook destination checks (SSRF protection).

Two layers:
- ``validate_webhook_url``: cheap, synchronous, no network. Used when an alert
  is configured, so obviously unsafe URLs are rejected with a 422.
- ``assert_public_destination``: resolves the hostname and checks every
  resulting IP. Used right before a webhook is sent, because a hostname that
  looked fine at configuration time may resolve to an internal address later.

Known limit: the IP checked here and the IP httpx finally connects to come from
two separate DNS lookups, so a DNS-rebinding attacker with a very short TTL can
still win the race. Closing that fully requires pinning the connection to the
validated IP (custom httpx transport) or sending webhooks through an egress
proxy that blocks internal ranges.
"""

import asyncio
import ipaddress
import socket
from urllib.parse import urlsplit

MAX_URL_LENGTH = 500  # matches AlertConfig.webhook_url column
ALLOWED_PORT = 443

_BLOCKED_HOSTNAMES = {"localhost", "localhost.localdomain", "metadata.google.internal"}
_BLOCKED_SUFFIXES = (".localhost", ".local", ".internal", ".lan", ".home.arpa")


class UnsafeWebhookURL(ValueError):
    """Raised when a webhook URL is not an acceptable public HTTPS endpoint."""


def _is_public_ip(ip: ipaddress.IPv4Address | ipaddress.IPv6Address) -> bool:
    if isinstance(ip, ipaddress.IPv6Address) and ip.ipv4_mapped:
        ip = ip.ipv4_mapped
    return ip.is_global and not ip.is_multicast


def validate_webhook_url(url: str) -> str:
    """Syntactic validation. Returns the URL unchanged or raises UnsafeWebhookURL."""
    if len(url) > MAX_URL_LENGTH:
        raise UnsafeWebhookURL(f"URL longer than {MAX_URL_LENGTH} characters")

    try:
        parts = urlsplit(url)
        port = parts.port
    except ValueError as exc:
        raise UnsafeWebhookURL("Malformed URL") from exc

    if parts.scheme != "https":
        raise UnsafeWebhookURL("Webhook URL must use https")
    if parts.username or parts.password:
        raise UnsafeWebhookURL("Credentials in the URL are not allowed")
    if port not in (None, ALLOWED_PORT):
        raise UnsafeWebhookURL(f"Only port {ALLOWED_PORT} is allowed")

    host = (parts.hostname or "").rstrip(".").lower()
    if not host:
        raise UnsafeWebhookURL("URL has no hostname")
    if host in _BLOCKED_HOSTNAMES or host.endswith(_BLOCKED_SUFFIXES):
        raise UnsafeWebhookURL("Internal hostnames are not allowed")

    try:
        literal = ipaddress.ip_address(host)
    except ValueError:
        literal = None  # a regular hostname; checked again at send time
    if literal is not None and not _is_public_ip(literal):
        raise UnsafeWebhookURL("Private or reserved IP addresses are not allowed")

    return url


async def assert_public_destination(url: str) -> None:
    """Validate the URL and make sure every IP it resolves to is public."""
    validate_webhook_url(url)
    host = (urlsplit(url).hostname or "").rstrip(".")

    loop = asyncio.get_running_loop()
    try:
        infos = await loop.getaddrinfo(host, ALLOWED_PORT, type=socket.SOCK_STREAM)
    except socket.gaierror as exc:
        raise UnsafeWebhookURL("Hostname could not be resolved") from exc

    if not infos:
        raise UnsafeWebhookURL("Hostname could not be resolved")

    for _family, _type, _proto, _canon, sockaddr in infos:
        ip = ipaddress.ip_address(sockaddr[0])
        if not _is_public_ip(ip):
            raise UnsafeWebhookURL("Hostname resolves to a non-public address")
