import hashlib
import json
import time
from collections import OrderedDict
from threading import Lock
import redis


class SearchCache:
    def __init__(self, url=None, ttl=120, clock=time.monotonic, max_memory_bytes=8 * 1024**2):
        self.redis = redis.Redis.from_url(url, socket_connect_timeout=0.3, socket_timeout=0.3) if url else None
        self.ttl, self.clock, self.memory = ttl, clock, OrderedDict()
        self.mode = "redis" if url else "memory"
        self.hits = 0
        self.lock = Lock()
        self.max_memory_bytes = max_memory_bytes
        self.memory_bytes = 0

    @staticmethod
    def key(query):
        # Every constraint, party count and source version contributes. Origins are normalized.
        return "farewander:fixture:v2:" + hashlib.sha256(query.model_dump_json().encode()).hexdigest()

    def get(self, key):
        if self.redis:
            try:
                value = self.redis.get(key)
                self.mode = "redis"
                if value:
                    self.hits += 1
                    return json.loads(value)
                return None
            except redis.RedisError:
                self.mode = "memory_degraded"
        with self.lock:
            entry = self.memory.get(key)
            if entry and entry[0] > self.clock():
                self.hits += 1
                return json.loads(entry[1])
            if entry:
                self.memory_bytes -= len(self.memory.pop(key)[1])
        return None

    def put(self, key, value):
        encoded = json.dumps(value, separators=(",", ":")).encode()
        if self.redis:
            try:
                self.redis.setex(key, self.ttl, encoded)
                self.mode = "redis"
                return
            except redis.RedisError:
                self.mode = "memory_degraded"
        with self.lock:
            old = self.memory.pop(key, None)
            if old:
                self.memory_bytes -= len(old[1])
            if len(encoded) > self.max_memory_bytes:
                return
            self.memory[key] = (self.clock() + self.ttl, encoded)
            self.memory_bytes += len(encoded)
            while len(self.memory) > 128 or self.memory_bytes > self.max_memory_bytes:
                _, (_, evicted) = self.memory.popitem(last=False)
                self.memory_bytes -= len(evicted)
