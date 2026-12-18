import time
from contextlib import contextmanager
from types import SimpleNamespace
from uuid import uuid4

import jwt
import pytest
from cryptography.hazmat.primitives.asymmetric import rsa
from fastapi.testclient import TestClient
from sqlalchemy import text

import auth
import access
from main import app, engine

client = TestClient(app, base_url="http://testserver/api/v1/")
key = rsa.generate_private_key(public_exponent=65537, key_size=2048)


@pytest.fixture(autouse=True)
def signing_key(monkeypatch):
    monkeypatch.setattr(auth.keys, "get_signing_key_from_jwt",
                        lambda token: SimpleNamespace(key=key.public_key()))


def headers(user, **overrides):
    claims = dict(iss=auth.ISSUER, sub=user, aud="aether-api", azp="aether-web",
                  typ="Bearer", email_verified=True, iat=int(time.time()), exp=int(time.time())+600)
    token = jwt.encode({**claims, **overrides}, key, algorithm="RS256")
    return {"Authorization": f"Bearer {token}"}


@pytest.mark.parametrize("changes,status", [
    ({"exp": 1}, 401), ({"iss": "wrong"}, 401), ({"aud": "wrong"}, 401),
    ({"email_verified": False}, 403), ({"typ": "ID"}, 401),
])
def test_bad_token(changes, status):
    assert client.get("me", headers=headers(str(uuid4()), **changes)).status_code == status


@pytest.fixture
def isolated_db(monkeypatch):
    # Run each API request inside a savepoint. Roll back the outer test transaction.
    with engine.connect() as connection:
        outer = connection.begin()

        @contextmanager
        def begin():
            with connection.begin_nested():
                yield connection

        monkeypatch.setattr(access, "engine", SimpleNamespace(begin=begin))
        try:
            yield
        finally:
            outer.rollback()


def test_isolation_and_revocation(isolated_db):
    assert client.get("me").status_code == 401
    a, b = str(uuid4()), str(uuid4())
    owner, other = headers(a), headers(b)
    assert client.get("me", headers=other).json()["user_id"] == b
    t = client.post("tenants", json={"name":"Test"}, headers=owner).json()["id"]
    client.post("tenants", json={"name":"Other"}, headers=other).raise_for_status()
    assert [r["id"] for r in client.get("tenants", headers=owner).json()["items"]] == [t]
    path = f"tenants/{t}/workspaces"
    assert client.get(path, headers=other).status_code == 404
    assert client.post(path, headers=other, json={"name":"X"}).status_code == 404
    w = client.post(path, headers=owner, json={"name":"X"}).json()["id"]
    members = f"{path}/{w}/members/"
    reader = {"role":"reader", "status":"active"}
    assert client.put(members+a, headers=owner, json=reader).status_code == 409
    assert client.put(members+b, headers=owner, json=reader).status_code == 404
    client.post(f"tenants/{t}/members", headers=owner,
                json={"user_id":b, "role":"member"}).raise_for_status()
    assert client.get(path, headers=other).json()["items"] == []
    assert client.post(path, headers=other, json={"name":"Y"}).status_code == 403
    client.put(members+b, headers=owner, json=reader).raise_for_status()
    assert client.get(path, headers=other).json()["items"][0]["role"] == "reader"
    assert client.put(members+a, headers=other, json=reader).status_code == 403
    client.put(members+b, headers=owner, json={**reader,"status":"inactive"}).raise_for_status()
    assert client.get(path, headers=other).json()["items"] == []
    with engine.connect() as db:
        assert db.scalar(text("SELECT count(*) FROM tenants")) == 0



@pytest.fixture
def space(isolated_db):
    actor = str(uuid4())
    owner = headers(actor)
    t = client.post("tenants", json={"name":"Test"}, headers=owner).json()["id"]
    root = f"tenants/{t}/workspaces"
    w = client.post(root, headers=owner, json={"name":"X"}).json()["id"]
    return owner, actor, f"{root}/{w}"


def issue(path, owner, scopes, status=201):
    response = client.post(path+"/keys", headers=owner, json={
        "scopes": scopes, "expires_at": int(time.time())+600,
    })
    assert response.status_code == status
    if status == 201:
        assert response.headers["cache-control"] == "no-store"
        key = response.json()
        return key["id"], {"X-API-Key": key["secret"]}


def test_key_lifecycle(space):
    owner, actor, path = space
    kid, key = issue(path, owner, ["workspace:read"])
    assert client.get(path, headers=key).json()["role"] == "admin"
    assert client.get(path+"/audit", headers=key).status_code == 403
    assert client.get(path+"/keys", headers=key).status_code == 401
    assert client.get(path.rsplit("/", 1)[0]+"/"+str(uuid4()), headers=key).status_code == 401
    assert client.get(path, headers={**key, **owner}).status_code == 400
    assert client.delete(path+"/keys/"+kid, headers=owner).status_code == 204
    assert client.get(path, headers=key).status_code == 401
    _, monitor = issue(path, owner, ["usage:read", "audit:read"])
    usage = client.get(path+"/usage", headers=monitor).json()["items"]
    assert any(r["key_id"] == kid and r["operation"] == "workspace" for r in usage)
    events = client.get(path+"/audit", headers=monitor).json()["items"]
    assert [r["action"] for r in events if r["target_id"] == kid] == ["key.revoked", "key.created"]
    page = client.get(path+"/audit?limit=1", headers=owner).json()
    assert page["next_cursor"] == events[0]["id"]
    assert client.get(path+"/audit", params={"cursor": page["next_cursor"]},
                      headers=owner).json()["items"] == events[1:]
    for endpoint in ("keys", "usage", "audit"):
        response = client.get(path+"/"+endpoint, headers=owner)
        assert response.status_code == 200 and key["X-API-Key"] not in response.text
    expired = {"scopes":["workspace:read"], "expires_at":int(time.time())-10}
    assert client.post(path+"/keys", headers=owner, json=expired).status_code == 422


def test_key_follows_membership(space):
    owner, actor, path = space
    uid = str(uuid4())
    member = headers(uid)
    client.get("me", headers=member).raise_for_status()
    client.post(path.split("/workspaces")[0]+"/members", headers=owner,
                json={"user_id":uid,"role":"member"}).raise_for_status()
    def change(role, status="active"):
        client.put(path+"/members/"+uid, headers=owner,
                   json={"role":role, "status":status}).raise_for_status()

    change("admin")
    kid, key = issue(path, member, ["audit:read","workspace:read"])
    assert client.get(path+"/audit", headers=key).status_code == 200
    change("reader")
    assert client.get(path+"/audit", headers=key).status_code == 403
    issue(path, member, ["usage:read"], 403)
    other, _ = issue(path, owner, ["workspace:read"])
    assert client.delete(path+"/keys/"+other, headers=member).status_code == 404
    change("reader","inactive")
    change("reader")
    assert client.get(path, headers=key).status_code == 401
    events = client.get(path+"/audit", headers=owner).json()["items"]
    assert any(e["actor_id"] == actor and e["target_id"] == uid
               and e["status"] == "inactive" for e in events)


@pytest.mark.parametrize("setting", ["USER_LIMIT","TENANT_LIMIT"])
def test_rate_limit(space, setting, monkeypatch):
    owner, actor, path = space
    _, key = issue(path, owner, ["workspace:read"])
    monkeypatch.setattr(access.limits, setting, 1)
    response = client.get(path, headers=key)
    assert response.status_code == 429
    assert 1 <= int(response.headers["retry-after"]) <= 60


def test_documents(space, monkeypatch):
    import objects
    blobs = {}
    monkeypatch.setattr(objects, "save", lambda path, data: blobs.update({path:data}))
    owner, actor, path = space
    docs = path+"/documents"
    h = {**owner, "Idempotency-Key":"a"}

    def upload(data=b"policy", filename="test.txt"):
        return client.post(docs, headers=h, data={"title":"Test"}, files={"file":(filename,data)})

    assert upload(b"x" * (objects.LIMIT+1)).status_code == 413
    assert upload(filename="a.exe").status_code == 415
    assert upload(filename="a.pdf").status_code == 415
    first = upload()
    first.raise_for_status()
    item = first.json()
    assert upload().json() == item and len(blobs) == 1
    assert upload(b"different").status_code == 409
    doc = docs+"/"+item["document_id"]
    job = path+"/ingestions/"+item["ingestion_id"]
    assert client.get(job, headers=owner).json()["status"] == "queued"
    uid = str(uuid4())
    reader = headers(uid)
    client.get("me", headers=reader).raise_for_status()
    client.post(path.split("/workspaces")[0]+"/members", headers=owner,
                json={"user_id":uid,"role":"member"}).raise_for_status()
    client.put(path+"/members/"+uid, headers=owner,
               json={"role":"reader","status":"active"}).raise_for_status()
    assert not client.get(docs, headers=reader).json()["items"]
    assert client.get(job, headers=reader).status_code == 404
    client.put(doc+"/access", headers=owner, json={"visibility":"restricted",
               "reader_ids":[uid]}).raise_for_status()
    assert client.get(job, headers=reader).status_code == 200
    assert client.delete(doc, headers=reader).status_code == 403
    client.put(doc+"/access", headers=owner, json={"visibility":"restricted"}).raise_for_status()
    assert client.get(job, headers=reader).status_code == 404
    client.post(doc+"/versions", headers=h, files={"file":("a.txt",b"new")}).raise_for_status()
    assert len(client.get(doc+"/versions", headers=owner).json()["items"]) == 2
    client.post(doc+"/reprocess", headers=h, json={"version_id":item["version_id"]}).raise_for_status()
    assert len(blobs) == 2
    client.delete(doc, headers=owner).raise_for_status()
    assert client.get(job, headers=owner).status_code == 404


def test_empty_chat_and_private_history(space,monkeypatch):
    import providers
    owner, actor, path = space
    def down(*args):
        raise providers.ModelUnavailable()
    monkeypatch.setattr(providers,"embed",down)
    result = client.post(path+"/search", headers=owner, json={"query":"missing"})
    assert result.json() == {"items":[], "keyword_fallback":True}
    assert client.post(path+"/search", headers=owner,
                       json={"query":"missing","mode":"vector"}).status_code == 503
    threads = path+"/threads"
    tid = client.post(threads,headers=owner,json={"title":"Test"}).json()["thread_id"]
    url = threads+"/"+tid+"/messages"
    assert client.post(url,headers=owner,json={"question":"Q","provider":"hosted"}).status_code == 403
    reply = client.post(url,headers=owner,json={"question":"missing"})
    assert "insufficient_evidence" in reply.text and "event: citation" not in reply.text
    assert len(client.get(url,headers=owner).json()["items"]) == 2
    uid = str(uuid4())
    other = headers(uid)
    client.get("me", headers=other).raise_for_status()
    client.post(path.split("/workspaces")[0]+"/members", headers=owner,
                json={"user_id":uid,"role":"member"}).raise_for_status()
    client.put(path+"/members/"+uid, headers=owner,
               json={"role":"admin","status":"active"}).raise_for_status()
    assert client.get(url,headers=other).status_code == 404
    assert client.get(threads,headers=other).json()["items"] == []


def test_research_permissions_and_replay(space):
    owner, _, path = space
    tid = client.post(path+"/threads",headers=owner,json={"title":"Test"}).json()["thread_id"]
    url = path+"/threads/"+tid+"/research"
    h = {**owner,"Idempotency-Key":"comparison"}
    body = {"task":"Compare annual leave"}
    assert client.post(url,headers=owner,json=body).status_code == 422
    denied = dict(body,document_ids=[str(uuid4())])
    assert client.post(url,headers=h,json=denied).status_code == 404
    first = client.post(url,headers=h,json=body)
    first.raise_for_status()
    assert first.status_code == 202
    assert client.post(url,headers=h,json=body).json() == first.json()
    assert client.post(url,headers=h,json={"task":"other"}).status_code == 409
    run = path+"/research/"+first.json()["run_id"]
    assert client.get(run,headers=owner).json()["status"] == "queued"
    uid = str(uuid4())
    other = headers(uid)
    client.get("me", headers=other).raise_for_status()
    client.post(path.split("/workspaces")[0]+"/members", headers=owner,
                json={"user_id":uid,"role":"member"}).raise_for_status()
    client.put(path+"/members/"+uid, headers=owner,
               json={"role":"admin","status":"active"}).raise_for_status()
    assert client.get(run,headers=other).status_code == 404
    assert client.post(url,headers={**other,"Idempotency-Key":"other"},json=body).status_code == 404
    assert len(client.get(path+"/threads/"+tid+"/messages", headers=owner).json()["items"]) == 1


def test_commit_failure_never_returns_created(space, monkeypatch):
    """Simulate a deferred constraint error after a successful route handler."""
    from sqlalchemy.exc import IntegrityError

    owner, _, path = space
    original = access.engine.begin

    @contextmanager
    def reject_commit():
        with original() as db:
            yield db
            raise IntegrityError(None, None, SimpleNamespace(sqlstate="23505"))

    monkeypatch.setattr(access.engine, "begin", reject_commit)
    response = client.post(path+"/threads", headers=owner, json={"title":"Not committed"})
    assert response.status_code == 409
    monkeypatch.setattr(access.engine, "begin", original)
    assert client.get(path+"/threads", headers=owner).json()["items"] == []


def test_quota_outage_denies_request(isolated_db, monkeypatch):
    from redis.exceptions import ConnectionError

    def offline(*args):
        raise ConnectionError()

    monkeypatch.setattr(access.limits.cache, "eval", offline)
    response = client.get("me", headers=headers(str(uuid4())))
    assert response.status_code == 503


def test_embedding_outage(space, monkeypatch):
    import providers

    def offline(query):
        raise providers.ModelUnavailable()

    monkeypatch.setattr(providers, "embed", offline)
    owner, _, path = space
    for mode in ("hybrid", "vector"):
        response = client.post(path+"/search", headers=owner, json={"query":"travel", "mode":mode})
        if mode == "vector":
            assert response.status_code == 503
        else:
            assert response.raise_for_status().json() == {"items":[], "keyword_fallback":True}


def test_storage_outage_rolls_back_document(space, monkeypatch):
    import objects

    def offline(*args):
        raise OSError()

    monkeypatch.setattr(objects, "save", offline)
    owner, _, path = space
    docs = path+"/documents"
    response = client.post(docs, headers={**owner,"Idempotency-Key":"sample"},
                           files={"file":("policy.txt",b"Travel")}, data={"title":"Test"})
    assert response.status_code == 503
    assert client.get(docs, headers=owner).raise_for_status().json()["items"] == []
