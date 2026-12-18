"""Run with the full Compose stack. --restart requires the research service stopped."""
import subprocess
import sys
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


tenant = post("tenants", name="Research smoke")["id"]
root = f"tenants/{tenant}"
workspace = post(root+"/workspaces",name="Research")["id"]
path = root+"/workspaces/"+workspace
actor = reader
client.get("me").raise_for_status()
actor = owner
post(root+"/members",user_id=str(reader),role="member")
client.put(path+"/members/"+str(reader),json={"role":"reader","status":"active"}).raise_for_status()
docs = []
for days in (20,25):
    item = client.post(path+"/documents",headers={"Idempotency-Key":str(days)},
        data={"title":f"Policy {days}"},files={"file":("policy.txt",f"Annual leave is {days} days.")})
    data = item.raise_for_status().json()
    docs.append(data["document_id"])
    grant = path+"/documents/"+docs[-1]+"/access"
    client.put(grant,json={"visibility":"workspace"}).raise_for_status()
    for _ in range(20):
        status = client.get(path+"/ingestions/"+data["ingestion_id"]).raise_for_status().json()
        if status["embedded_count"] == 1:
            break
        time.sleep(1)
    assert status["embedded_count"] == 1, status

actor = reader
tid = post(path+"/threads",title="Compare leave")["thread_id"]
thread = path+"/threads/"+tid
restart = "--restart" in sys.argv


def submit(key):
    result = client.post(thread+"/research",headers={"Idempotency-Key":key},
        json={"task":"Compare annual leave","document_ids":docs}).raise_for_status()
    return path+"/research/"+result.json()["run_id"]


def advance(count):
    # A new OS process on each call proves that in-memory graph state is disposable.
    subprocess.run([sys.executable,"-c",
        f"from research_worker import tick; assert all(tick() for _ in range({count}))"],check=True)


url = submit("first")
if restart:
    advance(2)
    assert client.get(url).json()["stage"] == "analyst"
    advance(3)
for _ in range(40):
    run = client.get(url).raise_for_status().json()
    if run["status"] in ("failed","ready"):
        break
    time.sleep(1)
assert run["status"]=="ready",run
answer = client.get(thread+"/messages").json()["items"][-1]
assert answer["id"] == run["result_message_id"]
assert len(answer["citations"])==2 and "5 days" in answer["body"],answer
print("Reviewed comparison with two citations passed")
if restart:
    pending = submit("second")
    advance(2)
actor = owner
client.put(grant,json={"visibility":"restricted"}).raise_for_status()
actor = reader
if restart:
    advance(1)
    assert client.get(pending).json()["error_code"]=="access_changed"
    print("Process restart and access revocation during resume passed")
history = client.get(thread+"/messages").json()["items"]
answer = next(m for m in history if m["id"]==run["result_message_id"])
assert answer["redacted"] and not answer["body"] and not answer["citations"]
print("Saved research redaction passed")
