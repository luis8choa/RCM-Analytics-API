import socket
from unittest.mock import AsyncMock, patch

import httpx
import pytest

from app.security import (
    UnsafeWebhookURL,
    assert_public_destination,
    validate_webhook_url,
)
from app.services.alert_service import send_webhook

PUBLIC_IP = "93.184.216.34"


def _fake_dns(*ips):
    def fake(host, port, *args, **kwargs):
        return [
            (socket.AF_INET, socket.SOCK_STREAM, 6, "", (ip, 443)) for ip in ips
        ]

    return fake


@pytest.mark.parametrize(
    "url",
    [
        "https://hooks.example.com/rcm",
        "https://hooks.example.com:443/rcm?x=1",
        "https://webhook.site/test-rcm",
        "https://93.184.216.34/hook",
    ],
)
def test_validate_accepts_public_https(url):
    assert validate_webhook_url(url) == url


@pytest.mark.parametrize(
    "url",
    [
        "http://hooks.example.com/rcm",  # not https
        "ftp://hooks.example.com/rcm",
        "file:///etc/passwd",
        "https://localhost/hook",
        "https://LOCALHOST./hook",
        "https://service.internal/hook",
        "https://printer.local/hook",
        "https://127.0.0.1/hook",
        "https://127.1.2.3/hook",
        "https://10.0.0.5/hook",
        "https://172.16.0.1/hook",
        "https://192.168.1.10/hook",
        "https://169.254.169.254/latest/meta-data/",  # cloud metadata
        "https://100.64.0.1/hook",  # carrier-grade NAT
        "https://0.0.0.0/hook",
        "https://[::1]/hook",
        "https://[fe80::1]/hook",
        "https://[fd00::1]/hook",
        "https://[::ffff:127.0.0.1]/hook",  # IPv4-mapped loopback
        "https://user:pass@hooks.example.com/hook",
        "https://hooks.example.com:8443/hook",  # non-443 port
        "https://hooks.example.com:22/hook",
        "https:///nohost",
        "not a url",
        "",
        "https://hooks.example.com/" + "a" * 500,  # longer than the column
    ],
)
def test_validate_rejects_unsafe_urls(url):
    with pytest.raises(UnsafeWebhookURL):
        validate_webhook_url(url)


async def test_assert_public_destination_accepts_public_dns(monkeypatch):
    monkeypatch.setattr(socket, "getaddrinfo", _fake_dns(PUBLIC_IP))
    await assert_public_destination("https://hooks.example.com/rcm")


@pytest.mark.parametrize("ip", ["127.0.0.1", "10.0.0.5", "169.254.169.254"])
async def test_assert_public_destination_blocks_internal_resolution(monkeypatch, ip):
    monkeypatch.setattr(socket, "getaddrinfo", _fake_dns(ip))
    with pytest.raises(UnsafeWebhookURL):
        await assert_public_destination("https://looks-fine.example.com/rcm")


async def test_assert_public_destination_blocks_if_any_ip_is_internal(monkeypatch):
    monkeypatch.setattr(socket, "getaddrinfo", _fake_dns(PUBLIC_IP, "10.0.0.5"))
    with pytest.raises(UnsafeWebhookURL):
        await assert_public_destination("https://mixed.example.com/rcm")


async def test_assert_public_destination_blocks_unresolvable_host(monkeypatch):
    def boom(*args, **kwargs):
        raise socket.gaierror("nope")

    monkeypatch.setattr(socket, "getaddrinfo", boom)
    with pytest.raises(UnsafeWebhookURL):
        await assert_public_destination("https://does-not-exist.example.com/rcm")


async def test_send_webhook_does_not_call_internal_destination(monkeypatch):
    monkeypatch.setattr(socket, "getaddrinfo", _fake_dns("10.0.0.5"))
    with patch.object(httpx.AsyncClient, "post", new=AsyncMock()) as post:
        sent = await send_webhook("https://rebound.example.com/rcm", {"a": 1})
    assert sent is False
    post.assert_not_called()


async def test_send_webhook_posts_to_public_destination(monkeypatch):
    monkeypatch.setattr(socket, "getaddrinfo", _fake_dns(PUBLIC_IP))
    post = AsyncMock(return_value=httpx.Response(200))
    with patch.object(httpx.AsyncClient, "post", new=post):
        sent = await send_webhook("https://hooks.example.com/rcm", {"a": 1})
    assert sent is True
    post.assert_awaited_once()
    assert post.await_args.args[0] == "https://hooks.example.com/rcm"


async def test_send_webhook_reports_failure_on_http_error(monkeypatch):
    monkeypatch.setattr(socket, "getaddrinfo", _fake_dns(PUBLIC_IP))
    post = AsyncMock(return_value=httpx.Response(500))
    with patch.object(httpx.AsyncClient, "post", new=post):
        assert await send_webhook("https://hooks.example.com/rcm", {}) is False
