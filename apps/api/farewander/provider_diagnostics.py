"""Classify provider transport exceptions without exposing exception text."""
import re

from .providers import ProviderFailure


def classify_failure(exc: Exception) -> ProviderFailure:
    chain, seen = [], set()
    current = exc
    while current is not None and id(current) not in seen:
        seen.add(id(current))
        chain.append(current)
        nested = current.__cause__ or current.__context__ or getattr(current, "reason", None)
        current = nested if isinstance(nested, BaseException) else None
    text = " ".join(f"{type(item).__name__} {item}" for item in chain).lower()
    if re.search(r"http\s+(403|406)\b", text):
        return ProviderFailure("access_blocked")
    if re.search(r"http\s+401\b", text) or "authtoken" in text or "authentication" in text:
        return ProviderFailure("authentication")
    if re.search(r"http\s+429\b", text) or "rate limit" in text:
        return ProviderFailure("rate_limited")
    if re.search(r"http\s+5\d\d\b", text):
        return ProviderFailure("upstream_server_failure")
    if "timeout" in text or "timed out" in text:
        return ProviderFailure("timeout")
    if any(term in text for term in ("sslerror", "certificate verify failed", "tls handshake")):
        return ProviderFailure("tls_failure")
    if any(term in text for term in (
        "nameresolutionerror", "getaddrinfo failed", "name or service not known",
        "temporary failure in name resolution",
    )):
        return ProviderFailure("dns_failure")
    if any(isinstance(item, (ConnectionError, OSError)) for item in chain):
        return ProviderFailure("network_error")
    if "json" in text or "parse" in text or "schema" in text:
        return ProviderFailure("parse_error")
    return ProviderFailure("upstream_error")
