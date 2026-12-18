"""Exercise the real worker SQL against transaction-local copies of the tables."""
from contextlib import contextmanager
from types import SimpleNamespace
from unittest.mock import Mock
from uuid import uuid4

import pytest
from sqlalchemy import text

import worker
from database import engine
from parse_file import extract
from samples import samples


@pytest.mark.parametrize("kind,data", samples())
def test_passages(kind, data):
    chunks = extract(kind, data)
    assert any("approved" in value.lower() for _,value in chunks)
    assert all("offset" in locator for locator,_ in chunks)


@pytest.fixture
def pipeline(monkeypatch):
    with engine.connect() as db:
        outer = db.begin()
        for table in ("documents","versions","ingestions","chunks"):
            db.execute(text(f"CREATE TEMP TABLE {table} (LIKE public.{table} INCLUDING ALL) ON COMMIT DROP"))
        ids = {k:uuid4() for k in ("t","w","d","v","j","a")}
        db.execute(text("""
            INSERT INTO documents(tenant_id,workspace_id,id,owner_id,title,requested_id)
            VALUES (:t,:w,:d,:a,'Test',:j)
        """),ids)
        db.execute(text("""
            INSERT INTO versions(tenant_id,workspace_id,document_id,id,number,object_key,format,sha256,size_bytes)
            VALUES (:t,:w,:d,:v,1,'file','txt','sha',1)
        """),ids)
        db.execute(text("""
            INSERT INTO ingestions(id,tenant_id,workspace_id,document_id,version_id,actor_id,
                operation,request_key,fingerprint) VALUES (:j,:t,:w,:d,:v,:a,'create','key','hash')
        """),ids)

        @contextmanager
        def begin():
            with db.begin_nested():
                yield db

        monkeypatch.setattr(worker, "engine", SimpleNamespace(begin=begin))
        try:
            yield db, ids["j"], Mock()
        finally:
            outer.rollback()


def test_expired_lease_and_duplicate_delivery(pipeline):
    db, job, channel = pipeline
    assert worker.dispatch(channel)
    old = worker.claim(job)
    assert worker.claim(job) is None
    db.execute(text("UPDATE ingestions SET lease_until=now()-interval '1 second'"))
    assert worker.dispatch(channel)
    new = worker.claim(job)
    assert new.attempt == 2
    worker.finish(old, [[{}, "stale"]])
    assert not db.scalar(text("SELECT count(*) FROM chunks"))
    worker.finish(new, [[{"line":1}, "current"]])
    worker.process(job)
    assert db.execute(text("SELECT body FROM chunks")).scalars().all() == ["current"]
    assert db.scalar(text("SELECT active_id FROM documents")) == job


def test_retries_and_dead_letters(pipeline, monkeypatch):
    db, job, channel = pipeline
    monkeypatch.setattr(worker.objects, "load", Mock(side_effect=OSError()))
    for i in range(3):
        assert worker.dispatch(channel)
        worker.process(job)
        if i < 2:
            assert not worker.dispatch(channel)
            db.execute(text("UPDATE ingestions SET dispatch_at=now()"))
    assert worker.dispatch(channel)
    assert channel.basic_publish.call_args.args[1] == worker.DEAD
    assert not worker.dispatch(channel)
    assert db.execute(text("SELECT status,attempt FROM ingestions")).one() == ("failed",3)
