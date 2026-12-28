"""Select the single configured production provider without network at startup."""
import os

from .cache import SearchCache
from .frontier_http import FrontierHTTPAdapter
from .frontier_sdk import FrontierFlightsAdapter
from .provider_pool import Capabilities, ProviderPool, Source
from .providers import FixtureProvider


def setting_int(name, default, low, high):
    try:
        return min(high, max(low, int(os.getenv(name, str(default)))))
    except ValueError:
        return default


def make_provider_pool(cache: SearchCache):
    mode = os.getenv("FARE_PROVIDER", "fixture").strip().lower()
    if mode == "fixture":
        provider = FixtureProvider()
        return ProviderPool(cache, [Source(
            provider, Capabilities(frozenset({"pass", "paid"}), True, 0, 120, True)
        )]), provider, True
    if mode == "frontier_http":
        provider = FrontierHTTPAdapter(max_operations=setting_int(
            "FRONTIER_HTTP_MAX_OPERATIONS_PER_SEARCH", 6, 1, 30),
            coordination_redis=cache.redis)
        caps = Capabilities(
            frozenset({"pass", "paid", "award"}), False,
            setting_int("FRONTIER_HTTP_REQUESTS_PER_MINUTE", 12, 1, 60),
            setting_int("FRONTIER_HTTP_CACHE_TTL_SECONDS", 1800, 300, 21600),
            False,
        )
        return ProviderPool(cache, [Source(provider, caps)]), provider, False
    if mode != "frontier_flights_sdk":
        raise RuntimeError("FARE_PROVIDER must be fixture, frontier_http, or frontier_flights_sdk")
    if os.getenv("FRONTIER_SDK_ACCESS_PERMITTED", "false").lower() != "true":
        raise RuntimeError("Frontier SDK automation requires explicit operator confirmation of permitted access")
    provider = FrontierFlightsAdapter(max_operations=setting_int(
        "FRONTIER_SDK_MAX_OPERATIONS_PER_SEARCH", 20, 1, 64))
    caps = Capabilities(
        frozenset({"pass", "paid", "award"}), False,
        setting_int("FRONTIER_SDK_REQUESTS_PER_MINUTE", 60, 1, 1000),
        setting_int("FRONTIER_SDK_CACHE_TTL_SECONDS", 3600, 300, 86400),
        False,
    )
    return ProviderPool(cache, [Source(provider, caps)]), provider, False
