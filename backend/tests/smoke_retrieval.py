"""Run inside the tests container with the complete local stack running.

Synthetic principals in this process only. Uses real Postgres, MinIO, workers and inference.
"""
import json
import time
from uuid import uuid4

from fastapi.testclient import TestClient

from auth import authenticate
from main import app

owner, reader = uuid4(), uuid4()
actor = owner
app.dependency_overrides[authenticate] = lambda: actor
client = TestClient(app,base_url="http://testserver/api/v1/")


def post(url, **payload):
    return client.post(url,json=payload).raise_for_status().json()


tenant = post("tenants", name="Retrieval smoke")["id"]
root = f"tenants/{tenant}"
workspace = post(root+"/workspaces",name="RAG")["id"]
path = root+"/workspaces/"+workspace
actor = reader
client.get("me").raise_for_status()
actor = owner
post(root+"/members",user_id=str(reader),role="member")
client.put(path+"/members/"+str(reader),json={"role":"reader","status":"active"}).raise_for_status()
docs = path+"/documents"
data = b"""Employees receive 25 days of annual leave.
Travel expenses above 300 euros require manager approval.
The office closes at six on Friday.
Domestic shipping takes three business days."""
item = client.post(docs,headers={"Idempotency-Key":"sample"},data={"title":"Handbook"},
                   files={"file":("policy.txt",data)}).raise_for_status().json()
grant = docs+"/"+item["document_id"]+"/access"
client.put(grant,json={"visibility":"restricted","reader_ids":[str(reader)]}).raise_for_status()
actor = reader
cases = [("annual leave",1),("travel expenses",2),("office closing time",3),("delivery time",4)]
search = path+"/search"
for i in range(25):
    rows = post(search,query="travel",mode="vector")["items"]
    if len(rows) == 4:
        break
    time.sleep(1)
assert len(rows) == 4, "Wait for the embedding service and indexer"
configs = {
    "vector":{"mode":"vector","rerank":False,"rewrite":False},
    "keyword":{"mode":"keyword","rerank":False,"contextual":False},
    "hybrid":{"rerank":False,"contextual":False,"rewrite":False},
    "title":{"rerank":False,"rewrite":False},
    "rerank":{"rewrite":False},
    "rewrite":{},
    "multi":{"multi_query":True},
    "filtered":{"filters":{"format":"txt"}},
}
for name,config in configs.items():
    hits = 0
    for question,line in cases:
        results = post(search,query=question,**config)["items"]
        hits += bool(results and results[0]["locator"]["line"] == line)
    print(name,hits,"of",len(cases),flush=True)
assert not post(search,query="travel",filters={"format":"pdf"})["items"]
tid = post(path+"/threads",title="Q&A")["thread_id"]
messages = path+"/threads/"+tid+"/messages"
response = client.post(messages,json={"question":"What are travel expenses?"}).raise_for_status()
events = [json.loads(s[6:]) for s in response.text.splitlines() if s.startswith("data: ")]
print("Answer provider",events[-1]["provider"])
assert events[-1]["outcome"]=="answered", events
ref = events[-2]
assert ref["version_id"] == item["version_id"] and ref["locator"]["line"] == 2, events
url = path+"/chunks/"+ref["chunk_id"]
assert client.get(url).json()["text"] == "".join(e.get("text","") for e in events)
actor = owner
client.put(grant,json={"visibility":"restricted"}).raise_for_status()
actor = reader
assert not post(search,query="travel")["items"]
assert client.get(url).status_code == 404
answer = client.get(messages).json()["items"][-1]
assert answer["redacted"] and not answer["body"] and not answer["citations"]
print("Verified exact passage, filters, revocation and history redaction")
