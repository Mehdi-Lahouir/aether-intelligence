"""Run against the local Compose stack. Leaves one synthetic workspace."""
import time

import httpx

from samples import samples
from smoke_keycloak import token

api = httpx.Client(base_url="http://api:8000/api/v1/", headers={"Authorization":"Bearer "+token})
t = api.post("tenants", json={"name":"Ingestion smoke"}).raise_for_status().json()["id"]
root = f"tenants/{t}/workspaces"
w = api.post(root, json={"name":"Samples"}).raise_for_status().json()["id"]
base = root+"/"+w
docs = base+"/documents"


def wait(job, expected):
    for _ in range(15):
        time.sleep(1)
        result = api.get(base+"/ingestions/"+job).raise_for_status().json()
        if result["status"] in ("failed","ready"):
            assert result["status"] == expected, result
            if expected == "ready":
                assert result["chunk_count"] > 0
            return
    raise AssertionError(result)


jobs = {}
for kind, data in samples():
    response = api.post(docs, files={"file":("test."+kind,data)}, data={"title":kind},
                        headers={"Idempotency-Key":kind})
    jobs[kind] = response.raise_for_status().json()
for kind, job in jobs.items():
    wait(job["ingestion_id"], "ready")
    print(kind, "ready")
first = jobs["txt"]
doc = docs+"/"+first["document_id"]
bad = api.post(doc+"/versions", headers={"Idempotency-Key":"bad"},
               files={"file":("broken.pdf",b"%PDF-not-a-pdf")}).raise_for_status().json()
wait(bad["ingestion_id"], "failed")
items = api.get(docs).raise_for_status().json()["items"]
assert next(d for d in items if d["id"] == first["document_id"])["active_id"] == first["ingestion_id"]
print("Failed replacement preserved previous version")
