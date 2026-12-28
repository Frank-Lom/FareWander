"""Profile fixture search in-process. Run with PYTHONPATH=apps/api."""
import resource
import statistics
import time
import tracemalloc

from farewander.cache import SearchCache
from farewander.main import create_app
from fastapi.testclient import TestClient

QUERY = {
    "origins": ["DFW"],
    "destinations": ["LAS", "DTW", "SRQ", "JFK", "LGA", "EWR", "DEN", "MCO"],
    "start_date": "2027-01-01",
    "end_date": "2027-02-01",
}


def main():
    app = create_app("sqlite://")
    app.state.cache = SearchCache()
    with TestClient(app) as client:
        def sample(cold):
            if cold:
                app.state.cache = SearchCache()
            start = time.perf_counter()
            response = client.post("/api/search", json=QUERY)
            response.raise_for_status()
            return (time.perf_counter() - start) * 1000, response

        for cold in (True, False):
            samples = [sample(cold) for _ in range(20)]
            times = sorted(timing for timing, _ in samples)
            response = samples[-1][1]
            print(f"{'cold' if cold else 'warm'} p50={statistics.median(times):.1f} ms "
                  f"p95={times[18]:.1f} ms; {response.json()['total_matches']:,} matches, "
                  f"{len(response.content):,} response bytes")

        tracemalloc.start()
        sample(True)
        _, peak = tracemalloc.get_traced_memory()
        tracemalloc.stop()
        print(f"Peak traced Python allocations {peak:,} bytes")
        print(f"Process peak RSS {resource.getrusage(resource.RUSAGE_SELF).ru_maxrss:,} KiB (Linux)")


if __name__ == "__main__":
    main()
