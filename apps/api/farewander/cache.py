import hashlib
import json
import time
from collections import OrderedDict
from threading import Lock
import redis


class SearchCache:
    def __init__(self, url=None, ttl=120, clock=time.monotonic):
        self.redis = redis.Redis.from_url(url, socket_connect_timeout=0.3, socket_timeout=0.3) if url else None
        self.ttl, self.clock, self.memory = ttl, clock, OrderedDict()
        self.mode = "redis" if url else "memory"
        self.hits = 0
        self.lock = Lock()

    @staticmethod
    def key(query):
        # Every constraint, party count and source version contributes. Origins are normalized.
        return "farewander:fixture:v1:" + hashlib.sha256(query.model_dump_json().encode()).hexdigest()

    def get(self, key):
        if self.redis:
            try:
                value = self.redis.get(key)
                self.mode = "redis"
                if value:
                    self.hits += 1
                    return json.loads(value)
                self.mode = "redis"
                return None
            except redis.RedisError:
                self.mode = "memory_degraded"
        with self.lock:
            entry = self.memory.get(key)
            if entry and entry[0] > self.clock():
                self.hits += 1
                return json.loads(entry[1])
            self.memory.pop(key, None)
        return None

    def put(self, key, value):
        encoded = json.dumps(value)
        if self.redis:
            try:
                self.redis.setex(key, self.ttl, encoded)
                self.mode = "redis"
                return
            except redis.RedisError:
                self.mode = "memory_degraded"
        with self.lock:
            self.memory[key] = (self.clock() + self.ttl, encoded)
            while len(self.memory) > 128:
                self.memory.popitem(last=False)
