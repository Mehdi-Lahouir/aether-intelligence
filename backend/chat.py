import json
from typing import Literal
from uuid import UUID, uuid4

from fastapi import APIRouter, HTTPException
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import text

import providers
from access import DB
from retrieval import PREFIX, Filters, Search, retrieve, sources, terms
from workspace import check


class ThreadTitle(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)
    title: str = Field(min_length=1,max_length=120,pattern=r"^[^\x00]+$")



router = APIRouter(prefix=PREFIX+"/threads", tags=["Chat"])
EMPTY = "I couldn't find enough evidence in the accessible documents."


class Question(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True, extra="forbid")
    question: str = Field(min_length=1,max_length=450,pattern=r"^[^\x00]+$")
    filters: Filters = Field(default_factory=Filters)
    provider: Literal["local","hosted"] = "local"


def thread(db, t, w, tid):
    p = check(db,t,w)
    p["tid"] = tid
    if not db.scalar(text("""
        SELECT 1 FROM threads WHERE tenant_id=:t AND workspace_id=:w AND id=:tid
    """),p):
        raise HTTPException(404,"Thread not found")
    return p


@router.post("",status_code=201)
def create_thread(tenant_id: UUID, workspace_id: UUID, body: ThreadTitle, db: DB):
    p = check(db,tenant_id,workspace_id)
    tid = uuid4()
    db.execute(text("""
        INSERT INTO threads(tenant_id,workspace_id,id,owner_id,title)
        VALUES (:t,:w,:tid,actor(),:title)
    """),dict(p,tid=tid,title=body.title))
    return {"thread_id":tid}


@router.get("")
def threads(tenant_id: UUID, workspace_id: UUID, db: DB):
    p = check(db,tenant_id,workspace_id)
    rows = db.execute(text("""
        SELECT id,title,created_at FROM threads WHERE tenant_id=:t AND workspace_id=:w
        ORDER BY created_at DESC
    """),p)
    return {"items": rows.mappings().all()}


def citation(row):
    return {k:row[k] for k in ("chunk_id","document_id","version_id","title","locator")}


@router.get("/{tid}/messages")
def history(tenant_id: UUID, workspace_id: UUID, tid: UUID, db: DB):
    p = thread(db,tenant_id,workspace_id,tid)
    rows = db.execute(text("""
        SELECT id,role,body,provider,evidence,citations,created_at FROM messages
        WHERE tenant_id=:t AND workspace_id=:w AND thread_id=:tid ORDER BY sequence
    """),p).mappings().all()
    visible = sources(db,p,{cid for row in rows for cid in row.evidence})
    result = []
    for row in rows:
        hidden = not all(cid in visible for cid in row.evidence)
        result.append(dict(id=row.id,role=row.role,created_at=row.created_at,
                           provider=row.provider,redacted=hidden,body=None if hidden else row.body,
                           citations=[] if hidden else [citation(visible[c]) for c in row.citations]))
    return {"items":result}


def choose(question, rows, tenant, hosted):
    if not rows:
        return None, "none"
    for remote in ([True,False] if hosted else [False]):
        try:
            index = providers.select(question,rows,tenant,remote)
            if index:
                return rows[index-1], "hosted" if remote else "local"
            break
        except providers.ModelUnavailable:
            continue
    # A model timeout can still return a directly matching quote as a search result.
    wanted = set(terms(question))
    for row in rows:
        if wanted and wanted.issubset(set(terms(row["text"]))):
            return row, "exact-match"
    return None, "none"


def events(answer, references, mid, provider):
    def event(kind,data):
        return f"event: {kind}\ndata: {json.dumps(data,default=str)}\n\n"
    for offset in range(0,len(answer),80):
        yield event("delta", {"text":answer[offset:offset+80]})
    for ref in references:
        yield event("citation",ref)
    yield event("done", {"message_id":mid,"provider":provider,
                         "outcome":"answered" if references else "insufficient_evidence"})


@router.post("/{tid}/messages", response_class=StreamingResponse)
def ask(tenant_id: UUID, workspace_id: UUID, tid: UUID, body: Question, db: DB):
    p = thread(db,tenant_id,workspace_id,tid)
    hosted = body.provider == "hosted"
    if hosted and not providers.hosted_allowed(tenant_id):
        raise HTTPException(403,"Hosted inference disabled for this tenant")
    search = Search(query=body.question,limit=5,filters=body.filters)
    found = retrieve(db,p,search)["items"]
    wanted = set(terms(body.question))
    candidates = [r for r in found if providers.usable_evidence(r["text"]) and (
                  r.get("similarity",0)>=0.42 or
                  (wanted and len(wanted & set(terms(r["text"]))) >= len(wanted)/2))][:3]
    ids = [r["chunk_id"] for r in candidates]
    current = sources(db,p,ids,active=True)
    if len(current)!=len(ids):
        raise HTTPException(409,"Sources changed. Retry the question.")
    picked, provider = choose(body.question,[current[i] for i in ids],tenant_id,hosted)
    latest = sources(db,p,ids,active=True)
    if len(latest)!=len(ids):
        raise HTTPException(409,"Sources changed. Retry the question.")
    cited = [picked["chunk_id"]] if picked else []
    answer = latest[cited[0]]["text"] if cited else EMPTY
    mid = uuid4()
    db.execute(text("""
        INSERT INTO messages(tenant_id,workspace_id,thread_id,id,role,body,evidence,citations,provider)
        VALUES (:t,:w,:tid,:qid,'user',:question,'{}','{}',NULL),
               (:t,:w,:tid,:mid,'assistant',:answer,:ids,:cited,:provider)
    """),dict(p,qid=uuid4(),mid=mid,question=body.question,answer=answer,
              ids=ids,cited=cited,provider=provider))
    refs = [citation(latest[i]) for i in cited]
    return StreamingResponse(events(answer,refs,mid,provider),media_type="text/event-stream",
                             headers={"Cache-Control":"no-store"})
