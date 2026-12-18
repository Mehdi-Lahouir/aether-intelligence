import time
from concurrent.futures import ThreadPoolExecutor
from threading import Barrier

import pytest

from inference_cache import authorized, CompletionCache

ACTOR = {"t":"org", "w":"docs", "owner":"alice"}


def test_no_cross_scope_or_stale_reuse():
    cache = CompletionCache()
    with authorized(ACTOR,["a","b"]):
        assert cache.run("question",lambda:"first")=="first"
        assert cache.run("question",lambda:"unexpected")=="first"
        assert cache.run("changed",lambda:"new")=="new"
    for params,ids in [(ACTOR,["a"]),(ACTOR,["b","a"]),(ACTOR,["a","c"]),
                       (dict(ACTOR,owner="bob"),["a","b"]),(dict(ACTOR,w="other"),["a","b"])]:
        with authorized(params,ids):
            assert cache.run("question", lambda:"fresh")=="fresh"
    assert cache.run("question",lambda:"unscoped")=="unscoped"


def test_bounded_and_expires(monkeypatch):
    cache = CompletionCache(limit=1,ttl=2)
    clock = [1]
    monkeypatch.setattr(time,"monotonic",lambda:clock[0])
    with authorized(ACTOR,["a"]):
        cache.run("q",lambda:1)
        clock[0]+=3
        assert cache.run("q",lambda:2)==2
        cache.run("other",lambda:3)
        assert cache.run("q",lambda:4)==4
        with pytest.raises(ValueError):
            cache.run("error",lambda:int("invalid"))
        assert cache.run("error",lambda:5)==5


def test_overlapping_calls_share_generation():
    cache = CompletionCache()
    calls = []
    barrier = Barrier(4)

    def model():
        calls.append(True)
        time.sleep(.05)
        return "response"

    def ask(_):
        with authorized(ACTOR,["a"]):
            barrier.wait(timeout=5)
            return cache.run("same",model)

    with ThreadPoolExecutor(4) as pool:
        assert list(pool.map(ask,range(4)))==["response"]*4
    assert len(calls)==1
