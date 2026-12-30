import io
import json
import socket
import urllib.error
from email.message import Message

import pytest

from farewander import discord

URL = "https://discord.com/api/webhooks/123456789012345678/" + "a" * 48


class Response:
    status = 204
    headers = Message()
    def __enter__(self): return self
    def __exit__(self, *_args): return False


class Opener:
    def __init__(self, outcome): self.outcome = outcome
    def open(self, request, timeout):
        self.request, self.timeout = request, timeout
        if isinstance(self.outcome, Exception):
            raise self.outcome
        return self.outcome


def http_error(status, body, content_type="application/json", extra=None):
    headers = Message()
    headers["Content-Type"] = content_type
    for key, value in (extra or {}).items():
        headers[key] = value
    return urllib.error.HTTPError(URL, status, "failure", headers, io.BytesIO(body))


def test_post_has_compliant_agent_embed_and_mentions_disabled(monkeypatch):
    monkeypatch.setenv("APP_VERSION", "2.4.7-rc1")
    opener = Opener(Response())
    monkeypatch.setattr(discord, "build_opener", lambda *_args: opener)
    content = discord.trip_message({}, test=True)
    assert discord.send_message(URL, content) == (True, None)
    assert opener.request.get_header("User-agent") == "DiscordBot (https://github.com/Frank-Lom/FareWander, 2.4.7-rc1)"
    body = json.loads(opener.request.data)
    assert body["allowed_mentions"] == {"parse": []}
    assert body["embeds"][0]["title"] == "FareWander test notification"
    assert body["embeds"][0]["timestamp"].endswith("Z")


@pytest.mark.parametrize("status,code,category", [
    (401, 50027, "invalid_or_deleted_webhook"), (403, 50013, "missing_permissions"),
    (404, 10015, "invalid_or_deleted_webhook"), (406, 50035, "invalid_payload"),
    (429, 20028, "rate_limited"), (503, 0, "upstream_server_error"),
])
def test_http_diagnostics_are_structured_and_sanitized(monkeypatch, status, code, category):
    body = json.dumps({"message": "private raw response must not persist", "code": code}).encode()
    error = http_error(status, body, extra={"CF-Ray": "abc123-SEA", "Retry-After": "12"})
    opener = Opener(error)
    monkeypatch.setattr(discord, "build_opener", lambda *_args: opener)
    ok, diagnostic = discord.send_message(URL, "test")
    assert not ok
    assert diagnostic["http_status"] == status
    assert diagnostic["discord_code"] == code
    assert diagnostic["category"] == category
    assert diagnostic["content_type"] == "application/json"
    assert diagnostic["cloudflare_ray_id"] == "abc123-SEA"
    assert diagnostic["retry_after"] == "12"
    assert "private raw response" not in repr(diagnostic)
    assert discord._failure_code(diagnostic).startswith("discord_")


def test_cloudflare_html_and_malformed_json_are_distinguished(monkeypatch):
    error = http_error(403, b"<html>private edge body</html>", "text/html", {"CF-Ray": "r-ORD"})
    monkeypatch.setattr(discord, "build_opener", lambda *_args: Opener(error))
    ok, diagnostic = discord.send_message(URL, "test")
    assert not ok and diagnostic["category"] == "cloudflare_rejection"
    assert diagnostic["cloudflare_ray_id"] == "r-ORD"
    assert "private edge body" not in repr(diagnostic)

    error = http_error(400, b"{not json", "application/json")
    monkeypatch.setattr(discord, "build_opener", lambda *_args: Opener(error))
    ok, diagnostic = discord.send_message(URL, "test")
    assert not ok and diagnostic["category"] == "invalid_payload"
    assert "discord_code" not in diagnostic


def test_dns_and_tls_failures_are_sanitized(monkeypatch):
    monkeypatch.setattr(discord, "build_opener", lambda *_args: Opener(urllib.error.URLError(socket.gaierror("hidden host"))))
    ok, diagnostic = discord.send_message(URL, "test")
    assert not ok and diagnostic["category"] == "dns_resolution_failed"
    monkeypatch.setattr(discord, "build_opener", lambda *_args: Opener(urllib.error.URLError(__import__("ssl").SSLError("secret"))))
    ok, diagnostic = discord.send_message(URL, "test")
    assert not ok and diagnostic["category"] == "tls_failure"


def test_validation_uses_read_only_get_and_never_sends(monkeypatch):
    opener = Opener(Response())
    monkeypatch.setattr(discord, "build_opener", lambda *_args: opener)
    valid, diagnostic = discord.validate_webhook(URL)
    assert valid and diagnostic["category"] == "valid"
    assert opener.request.get_method() == "GET"
    assert opener.request.data is None
    assert opener.request.get_header("User-agent").startswith("DiscordBot (")
