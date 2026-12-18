import json
from typing import Literal
from uuid import UUID, uuid4

from fastapi import APIRouter, HTTPException
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import text

import providers
import answers
import outline
from inference_cache import authorized
from access import DB
from retrieval import PREFIX, Filters, Search, retrieve, sources, terms, overview_page, wants_overview
from workspace import check


class ThreadTitle(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)
    title: str = Field(min_length=1,max_length=120,pattern=r"^[^\x00]+$")



router = APIRouter(prefix=PREFIX+"/threads", tags=["Chat"])


class Question(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True, extra="forbid")
    question: str = Field(min_length=1,max_length=450,pattern=r"^[^\x00]+$")
    filters: Filters = Field(default_factory=Filters)
    provider: Literal["local","hosted"] = "local"
    mode: Literal["quote","explain"] = "quote"
    language: Literal["auto","en","fr","ar"] = "auto"


def thread(db, t, w, tid):
    p = check(db,t,w)
    p["tid"] = tid
    p["owner"] = db.scalar(text("""
        SELECT owner_id FROM threads WHERE tenant_id=:t AND workspace_id=:w AND id=:tid
    """),p)
    if not p["owner"]:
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


def respond(body, rows, tenant, lang):
    if not rows:
        return None, "none", None
    if body.provider == "hosted":
        picked, provider = choose(body.question,rows,tenant,True)
        return picked, provider, None
    # A clear MiniLM lead can return a verbatim quote without generation.
    if body.mode == "quote":
        first = rows[0].get("similarity",0)
        second = rows[1].get("similarity",0) if len(rows)>1 else 0
        if first >= .65 and first-second >= .08:
            return rows[0], "vector", None
    try:
        index = answers.select(body.question,rows)
        # Distractors can mask a cross-language match. Require a second,
        # explicit selection before using the best passage on its own.
        if not index and body.mode == "explain" and len(rows)>1:
            index = answers.select(body.question,rows[:1])
        if not index and body.mode == "explain":
            focused = answers.focus(body.question,rows[0])
            if focused:
                rows = [focused]
                index = 1
    except providers.ModelUnavailable:
        words = set(terms(body.question))
        for row in rows:
            if words and words.issubset(terms(row["text"])):
                return row, "exact-match", None
        return None, "none", None
    if not index:
        return None, "none", None
    picked = rows[index-1]
    if body.mode == "explain":
        try:
            answer = answers.explain(body.question,picked["text"],lang)
            if not answer:
                return None, "none", None
            return picked, "qwen-explain", answer
        except providers.ModelUnavailable:
            pass
    return picked, "qwen-quote", None


def checked_sources(db, p, ids):
    rows = sources(db,p,ids,active=True)
    if len(rows)!=len(ids):
        raise HTTPException(409,"Sources changed. Retry the question.")
    return rows


def document_answer(db,p,body,lang):
    """Keep structural answers limited to the caller's single selected PDF."""
    doc = body.filters.document_id
    if not doc or body.filters.format not in (None,"pdf") or body.provider!="local":
        return None
    if body.mode=="explain" and (outline.ORDER.search(outline.normalize(body.question))
                                 or not wants_overview(body.question)):
        hit = outline.navigate(db,p,doc,body.question)
        if hit:
            kind, items, ids = hit
            current = checked_sources(db,p,ids)
            if kind!="section":
                return ids,outline.describe(kind,items,lang),"outline"
            try:
                # The heading is a search hint, never itself proof of a fact.
                with authorized(p,ids):
                    answer = answers.explain(body.question,current[ids[0]]["text"],lang)
                if answer:
                    return ids,answer,"qwen-explain"
            except providers.ModelUnavailable:
                pass
    if not wants_overview(body.question):
        return None
    ids = [UUID(key) for key in overview_page(db,p,doc,body.question)]
    if not ids:
        return None
    current = checked_sources(db,p,ids)
    passage = ""
    for key in ids:
        row = current[key]
        overlap = max(0,len(passage)-row["locator"]["offset"])
        passage += row["text"][overlap:]
    if body.mode=="explain":
        try:
            with authorized(p,ids):
                answer = answers.explain(body.question,passage,lang)
            if answer:
                return ids,answer,"qwen-explain"
        except providers.ModelUnavailable:
            pass
    return ids,passage,"overview-quote"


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
    if hosted and body.mode == "explain":
        raise HTTPException(422,"Explanations require the local provider")
    lang = answers.language(body.question) if body.language=="auto" else body.language
    multilingual = body.mode == "explain"
    search = Search(query=body.question,limit=5,filters=body.filters,
                    mode="multilingual" if multilingual else "hybrid")
    result = document_answer(db,p,body,lang)
    if result:
        ids,generated,provider = result
        cited = ids
    else:
        found = retrieve(db,p,search)["items"]
        candidates = answers.candidates(body.question,found,multilingual)
        ids = [r["chunk_id"] for r in candidates]
        # retrieve() rechecks active visibility before returning candidates.
        with authorized(p,ids):
            picked, provider, generated = respond(body,candidates,tenant_id,lang)
        cited = [picked["chunk_id"]] if picked else []
    latest = checked_sources(db,p,ids)
    answer = (generated or latest[cited[0]]["text"]) if cited else answers.EMPTY[lang]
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
