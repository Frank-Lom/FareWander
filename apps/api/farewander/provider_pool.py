"""Shared quote lookup. Providers must be explicitly registered by the operator."""
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from math import ceil
from hashlib import sha256
from threading import Lock
from time import monotonic, time as wall_time
from email.utils import parsedate_to_datetime

from pydantic import TypeAdapter
from redis.exceptions import RedisError

from .cache import SearchCache
from .models import Quote, Search
from .providers import Provider, ProviderFailure

QUOTES = TypeAdapter(list[Quote])


@dataclass(frozen=True, slots=True)
class Capabilities:
    fares: frozenset[str]
    demo: bool
    requests_per_minute: int
    ttl_seconds: int
    complete_snapshots: bool = False


@dataclass(slots=True)
class Source:
    adapter: Provider
    capabilities: Capabilities
    last_success: str | None = None
    last_failure: str | None = None
    last_failure_code: str | None = None
    last_diagnostic: dict | None = None
    access_blocked: bool = False
    failures: int = 0
    retry_at: float = 0
    cooldown_seconds: int = 0
    requests: int = 0
    errors: int = 0
    cache_hits: int = 0
    latency_ms_avg: float = 0


@dataclass(slots=True)
class Observation:
    source: str
    fetched_at: str
    expires_at: str
    quotes: list[Quote]
    cached: bool
    complete: bool


class ProviderPool:
    def __init__(self, cache: SearchCache, sources: list[Source]):
        if len({source.adapter.name for source in sources}) != len(sources):
            raise ValueError("Provider names must be unique")
        self.cache = cache
        self.sources = sources
        self.demo = all(source.capabilities.demo for source in sources)
        self.locks = [Lock() for _ in range(8)]

    @staticmethod
    def coverage(query):
        # Fare, price and timing filters belong to the matcher, so overlapping
        # user requests with the same normalized inventory scope share quotes.
        return query.model_dump_json(include={
            "origins", "destinations", "start_date", "end_date", "return_end_date",
            "trip_type", "party", "alternate_returns",
        })

    def key(self, query):
        names = ",".join(s.adapter.name for s in self.sources)
        return "farewander:result:v3:" + sha256((names + query.model_dump_json()).encode()).hexdigest()

    def permitted(self, source):
        return self.permitted_cost(source, 1)

    def permitted_cost(self, source, cost):
        if cost <= 0:
            return False
        window = int(datetime.now(UTC).timestamp()) // 60
        if source.capabilities.demo:
            return True  # Deterministic local work, no supplier budget.
        # Shared hard budget for live adapters. Fail closed without Redis.
        if not self.cache.redis:
            return False
        key = f"farewander:budget:{source.adapter.name}:{window}"
        try:
            with self.cache.redis.pipeline() as pipe:
                count, _ = pipe.incrby(key, cost).expire(key, 120).execute()
            return count <= source.capabilities.requests_per_minute
        except RedisError:
            return False

    def _blocked(self, source):
        if source.access_blocked:
            return True
        if self.cache.redis is None:
            return False
        try:
            code = self.cache.redis.get(f"farewander:provider:blocked:{source.adapter.name}")
            source.access_blocked = bool(code)
            if code:
                decoded = code.decode("utf-8", "replace") if isinstance(code, bytes) else str(code)
                source.last_failure_code = decoded[:64]
                source.last_diagnostic = {"stage": "persisted_access_block", "http_status": None,
                                          "retry_after": None, "content_type": None,
                                          "response_bytes": None, "missing_fields": []}
        except RedisError:
            return False
        return source.access_blocked

    def _persist_block(self, source, code):
        source.access_blocked = True
        if self.cache.redis is not None:
            try:
                # No TTL: an explicit refusal requires an operator to clear this key.
                self.cache.redis.set(f"farewander:provider:blocked:{source.adapter.name}", code)
            except RedisError:
                pass

    def _retry_waiting(self, source):
        if monotonic() < source.retry_at:
            return True
        if self.cache.redis is None:
            return False
        key = f"farewander:provider:retry_until:{source.adapter.name}"
        try:
            value = self.cache.redis.get(key)
            if value is None:
                return False
            until = float(value)
            remaining = until - wall_time()
            if remaining > 0:
                source.retry_at = monotonic() + remaining
                return True
            self.cache.redis.delete(key)
        except (RedisError, TypeError, ValueError):
            return False
        return False

    def observe(self, query: Search, *, demo: bool):
        observations, unavailable = [], []
        fare_modes = {"pass", "paid"} if query.fare_mode == "mixed" else {query.fare_mode}
        for source in self.sources:
            caps = source.capabilities
            if caps.demo != demo or not fare_modes.intersection(caps.fares):
                continue
            key = "farewander:quotes:v1:" + sha256(
                (source.adapter.name + ":" + self.coverage(query)).encode()
            ).hexdigest()
            with self.locks[int(key[-2:], 16) % len(self.locks)]:
                cached = self.cache.get(key)
                now = datetime.now(UTC)
                if cached and datetime.fromisoformat(cached["expires_at"]) > now:
                    source.cache_hits += 1
                    observations.append(Observation(source.adapter.name, cached["fetched_at"],
                                                    cached["expires_at"], QUOTES.validate_python(cached["quotes"]),
                                                    True, cached.get("complete", caps.complete_snapshots)))
                    continue
                if self._blocked(source):
                    unavailable.append(source.adapter.name)
                    continue
                request_cost = source.adapter.request_budget(query) if hasattr(source.adapter, "request_budget") else 1
                if self._retry_waiting(source):
                    unavailable.append(source.adapter.name)
                    continue
                if not self.permitted_cost(source, request_cost):
                    if not caps.demo:
                        source.last_failure_code = "budget_exhausted"
                        source.last_diagnostic = {
                            "stage": "request_budget", "http_status": None,
                            "retry_after": None, "content_type": None,
                            "response_bytes": None, "missing_fields": [],
                        }
                    unavailable.append(source.adapter.name)
                    continue
                try:
                    started = monotonic()
                    quotes = source.adapter.search(query)
                    elapsed = max(0, (monotonic() - started) * 1000)
                    if len(quotes) > 4096 or any(
                        q.source != source.adapter.name or (q.confidence == "demo") != demo
                        or q.fare_mode not in caps.fares for q in quotes
                    ):
                        raise ValueError("Provider provenance or response size does not match registration")
                    source.latency_ms_avg = elapsed if not source.requests else (
                        source.latency_ms_avg * 0.8 + elapsed * 0.2
                    )
                    source.requests += 1
                except ProviderFailure as exc:
                    source.failures += 1
                    source.errors += 1
                    source.requests += 1
                    source.last_failure = now.isoformat()
                    source.last_failure_code = exc.code
                    source.last_diagnostic = exc.diagnostic
                    if exc.code in {"access_blocked", "authentication"}:
                        self._persist_block(source, exc.code)
                    delay = max(min(300, 2 ** min(source.failures, 8)), source.cooldown_seconds)
                    retry_after = exc.diagnostic.get("retry_after")
                    if exc.code == "rate_limited" and retry_after:
                        try:
                            delay = max(delay, int(retry_after))
                        except (TypeError, ValueError):
                            try:
                                retry_date = parsedate_to_datetime(retry_after)
                                if retry_date.tzinfo is None:
                                    retry_date = retry_date.replace(tzinfo=UTC)
                                delay = max(delay, int((retry_date - now).total_seconds()))
                            except (TypeError, ValueError, OverflowError):
                                pass
                    source.retry_at = monotonic() + max(0, delay)
                    if exc.code == "rate_limited" and self.cache.redis is not None:
                        try:
                            self.cache.redis.set(f"farewander:provider:retry_until:{source.adapter.name}",
                                                 str(wall_time() + delay), ex=max(1, ceil(delay)))
                        except RedisError:
                            pass
                    unavailable.append(source.adapter.name)
                    continue
                except Exception:
                    source.failures += 1
                    source.errors += 1
                    source.requests += 1
                    source.last_failure = now.isoformat()
                    source.last_failure_code = "upstream_error"
                    source.last_diagnostic = {"stage": "provider", "http_status": None,
                                              "retry_after": None, "content_type": None,
                                              "response_bytes": None, "missing_fields": []}
                    source.retry_at = monotonic() + min(300, 2 ** min(source.failures, 8))
                    unavailable.append(source.adapter.name)
                    continue
                fetched = now.isoformat()
                expires = (now + timedelta(seconds=caps.ttl_seconds)).isoformat()
                complete = caps.complete_snapshots and not getattr(source.adapter, "last_partial", False)
                source.last_success = fetched
                source.last_failure_code = None
                source.last_diagnostic = None
                source.failures = 0
                source.retry_at = 0
                if self.cache.redis is not None:
                    try:
                        self.cache.redis.delete(f"farewander:provider:retry_until:{source.adapter.name}")
                    except RedisError:
                        pass
                self.cache.put(key, {"fetched_at": fetched, "expires_at": expires, "complete": complete,
                                     "quotes": QUOTES.dump_python(quotes, mode="json")})
                observations.append(Observation(source.adapter.name, fetched, expires, quotes,
                                                False, complete))
        return observations, unavailable

    def health(self):
        return [{"source": s.adapter.name, "demo": s.capabilities.demo,
                 "fares": sorted(s.capabilities.fares),
                 "requests_per_minute": s.capabilities.requests_per_minute,
                 "ttl_seconds": s.capabilities.ttl_seconds, "last_success": s.last_success,
                 "last_failure": s.last_failure, "last_failure_code": s.last_failure_code,
                 "last_diagnostic": s.last_diagnostic,
                 "access_blocked": s.access_blocked,
                 "consecutive_failures": s.failures,
                 "backing_off": monotonic() < s.retry_at, "requests": s.requests,
                 "errors": s.errors, "cache_hits": s.cache_hits,
                 "latency_ms_avg": round(s.latency_ms_avg, 1)} for s in self.sources]
