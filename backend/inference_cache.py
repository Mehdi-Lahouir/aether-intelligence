"""Memoize local model work after authorization. Never cache database lookups."""
import hashlib
import json
import time
from collections import OrderedDict
from concurrent.futures import Future
from contextlib import contextmanager
from contextvars import ContextVar
from threading import Lock


_scope = ContextVar("inference_scope",default=None)


@contextmanager
def authorized(params, ids):
    key = (params["t"],params["w"],params["owner"],tuple(ids)) if ids else None
    token = _scope.set(key)
    try:
        yield
    finally:
        _scope.reset(token)


class CompletionCache:
    def __init__(self, limit=256, ttl=120):
        self.limit, self.ttl = limit, ttl
        self.results = OrderedDict()
        self.running = {}
        self.lock = Lock()

    def run(self, payload, compute):
        scope = _scope.get()
        if scope is None:
            return compute()
        # Hash the complete prompt, model settings and authorization scope.
        key = hashlib.sha256(json.dumps([scope,payload],default=str).encode()).digest()
        with self.lock:
            now = time.monotonic()
            while self.results and next(iter(self.results.values()))[0] <= now:
                self.results.popitem(last=False)
            if key in self.results:
                return self.results[key][1]
            future = self.running.get(key)
            leader = future is None
            if leader:
                future = self.running[key] = Future()
        if not leader:
            return future.result()
        try:
            result = compute()
            with self.lock:
                self.results[key] = (time.monotonic()+self.ttl,result)
                if len(self.results)>self.limit:
                    self.results.popitem(last=False)
            future.set_result(result)
            return result
        except BaseException as exc:
            future.set_exception(exc)
            raise
        finally:
            with self.lock:
                self.running.pop(key,None)


completions = CompletionCache()
