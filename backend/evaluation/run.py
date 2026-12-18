"""Run only as a standalone Docker test process. No public listener or live identity changes."""
import hashlib
import json
import os
import time
from collections import Counter, defaultdict
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from pathlib import Path
from threading import Thread
from types import SimpleNamespace
from unittest.mock import patch
from uuid import uuid4

import httpx
import jwt
import uvicorn
from cryptography.hazmat.primitives.asymmetric import rsa

import auth
import providers
from main import app
from models_setup import MODELS
from retrieval import Search

CORPUS = Path(__file__).with_name("corpus.psv")
RESULTS = Path("/results")
MODES = {mode: Search(query="placeholder", mode=mode, contextual=mode=="hybrid",
                      rewrite=mode=="hybrid", rerank=mode=="hybrid").model_dump(exclude={"query"})
         for mode in ("keyword","vector","hybrid")}
PROMPTS = set()


def client(key, actor):
    now = int(time.time())
    token = jwt.encode(dict(iss=auth.ISSUER, sub=str(actor), aud="aether-api", azp="aether-web",
                            typ="Bearer", email_verified=True, iat=now, exp=now+3600), key, algorithm="RS256")
    return httpx.Client(base_url="http://127.0.0.1:8081/api/v1/", timeout=60,
                        headers={"Authorization":"Bearer "+token})


def post(user, url, **data):
    return user.post(url,json=data).raise_for_status().json()


def wait_index(owner, docs, count):
    for _ in range(180):
        rows = owner.get(docs).raise_for_status().json()["items"]
        if len(rows)==count and all(r["active_id"] == r["requested_id"] and
                                    r["embedded_count"] == r["chunk_count"] > 0 for r in rows):
            return
        time.sleep(1)
    raise RuntimeError(rows)


def upload(owner, docs, title, data):
    return owner.post(docs,headers={"Idempotency-Key":title},data={"title":title},
                      files={"file":("policy.txt",data)}).raise_for_status().json()


def seed(owner, reader, uid, files):
    root = "tenants/"+post(owner,"tenants",name="Evaluation")["id"]
    path = root+"/workspaces/"+post(owner,root+"/workspaces",name="Benchmark")["id"]
    reader.get("me").raise_for_status()
    post(owner,root+"/members",user_id=uid,role="member")
    owner.put(path+"/members/"+uid,json={"role":"reader","status":"active"}).raise_for_status()
    docs = path+"/documents"
    documents = {}
    for title, data in files.items():
        doc = upload(owner,docs,title,data)
        documents[title] = doc
        if title != "Restricted":
            owner.put(docs+"/"+doc["document_id"]+"/access",json={"visibility":"workspace"}).raise_for_status()
    wait_index(owner,docs,len(files))
    sources = {}
    for title, doc in documents.items():
        rows = post(owner,path+"/search",query=title,mode="vector",limit=20,
                    filters={"document_id":doc["document_id"]})["items"]
        for row in rows:
            line = row["locator"]["line"]
            assert row["text"] == files[title].decode().splitlines()[line-1]
            assert row["version_id"] == doc["version_id"] and row["title"] == title
            sources[row["chunk_id"]] = f"{title}:{line}"
    assert len(sources) == sum(len(data.splitlines()) for data in files.values())
    return path, sources


def ask(user, path, question, **options):
    tid = post(user,path+"/threads",title="Evaluation")["thread_id"]
    url = path+"/threads/"+tid+"/messages"
    tokens = Counter()
    send = providers.post

    def counted(endpoint, *args, **kwargs):
        if "messages" in args[0]:
            PROMPTS.add(args[0]["messages"][0]["content"])
        result = send(endpoint,*args,**kwargs)
        usage = result["usage"]
        tokens["embedding" if "embeddings" in endpoint else "prompt"] += usage["prompt_tokens"]
        tokens["completion"] += usage.get("completion_tokens",0)
        return result

    with patch.object(providers,"post",counted):
        start = time.perf_counter()
        response = user.post(url,json={"question":question,**options}).raise_for_status()
        ms = round(1000*(time.perf_counter()-start),2)
    events = [json.loads(s[6:]) for s in response.text.splitlines() if s.startswith("data: ")]
    refs = [e for e in events if "chunk_id" in e]
    answer = "".join(e.get("text","") for e in events)
    assert events[-1]["outcome"] == ("answered" if refs else "insufficient_evidence")
    assert len(refs)<=1
    for ref in refs:
        source = user.get(path+"/chunks/"+ref["chunk_id"]).raise_for_status().json()
        assert all(source[k]==v for k,v in ref.items())
        if options.get("mode") != "explain" or events[-1]["provider"]!="qwen-explain":
            assert answer == source["text"]
    return dict(answer=answer,provider=events[-1]["provider"],ms=ms,tokens=dict(tokens),
                citation=refs[0]["chunk_id"] if refs else None), url


def load(reader, path, questions, allowed, workers):
    def request(q):
        start = time.perf_counter()
        try:
            result = post(reader,path+"/search",query=q)
            assert all(row["chunk_id"] in allowed for row in result["items"])
            status = "fallback" if result["keyword_fallback"] else "ok"
        except httpx.HTTPError as error:
            status = str(error.response.status_code) if isinstance(error,httpx.HTTPStatusError) else type(error).__name__
        return round((time.perf_counter()-start)*1000,2),status

    with ThreadPoolExecutor(workers) as pool:
        start = time.perf_counter()
        samples = list(pool.map(request,questions))
        elapsed = time.perf_counter()-start
    return dict(workers=workers,seconds=round(elapsed,3),samples=samples)


def run(owner, reader, outsider, uid):
    cases = []
    grouped = defaultdict(list)
    for line in CORPUS.read_text(encoding="utf-8-sig").splitlines():
        title, fact, q = line.split("|")
        if fact:
            grouped[title].append(fact)
        cases.append(dict(group=title,question=q,expected=fact or None,
                          gold=f"{title}:{len(grouped[title])}" if fact else None,
                          caller="owner" if title=="Restricted" else "reader"))
    files = {k:"\n".join(v).encode() for k,v in grouped.items()}
    path, sources = seed(owner,reader,uid,files)
    allowed = {cid for cid,label in sources.items() if not label.startswith("Restricted:")}
    print("Indexed",len(sources))
    for i, case in enumerate(cases,1):
        user = owner if case["caller"]=="owner" else reader
        q = case["question"]
        for mode, config in MODES.items():
            result = post(user,path+"/search",query=q,**config)
            assert not result["keyword_fallback"]
            ids = [r["chunk_id"] for r in result["items"]]
            assert user is owner or allowed.issuperset(ids)
            case[mode] = [sources[cid] for cid in ids]
        response, _ = ask(user,path,q)
        cid = response["citation"]
        assert not cid or user is owner or cid in allowed
        response["citation"] = sources.get(cid)
        case.update(response)
        if i%10==0:
            print("Completed",i)
    questions = [case["question"] for case in cases[:48]]
    loads = [load(reader,path,questions,allowed,n) for n in (1,4,8)]
    from evaluation.security import verify
    verify(owner,reader,outsider,path,sources,ask,post,upload,wait_index)
    cpu = next(s.split(":")[1].strip() for s in Path("/proc/cpuinfo").read_text().splitlines()
               if s.startswith("model name"))
    hashes = {str(f):hashlib.sha256(f.read_bytes()).hexdigest() for f in
              [CORPUS,Path("chat.py"),Path("answers.py"),Path("providers.py"),Path("retrieval.py")]}
    report = dict(utc=datetime.now(timezone.utc).isoformat(),cpu=cpu,cpus=os.cpu_count(),
                  memory=Path("/proc/meminfo").read_text().splitlines()[0],models=MODELS,
                  hashes=hashes,configs=MODES,bytes={k:len(v) for k,v in files.items()},
                  prompts=sorted(PROMPTS),cost_per_request=None,load=loads,unauthorized=0,broken_citations=0)
    (RESULTS/"cases.jsonl").write_text("".join(json.dumps(c)+"\n" for c in cases))
    (RESULTS/"run.json").write_text(json.dumps(report,indent=2)+"\n")
    print("Passed isolation and citation checks")


def evaluate(suite):
    key = rsa.generate_private_key(public_exponent=65537,key_size=2048)
    auth.keys.get_signing_key_from_jwt = lambda token: SimpleNamespace(key=key.public_key())
    server = uvicorn.Server(uvicorn.Config(app,host="127.0.0.1",port=8081,log_level="error"))
    thread = Thread(target=server.run,daemon=True)
    thread.start()
    while not server.started:
        assert thread.is_alive()
        time.sleep(.05)
    uid = str(uuid4())
    try:
        with client(key,uuid4()) as owner, client(key,uid) as reader, client(key,uuid4()) as outsider:
            suite(owner,reader,outsider,uid)
    finally:
        server.should_exit = True
        thread.join(5)


if __name__=="__main__":
    evaluate(run)
