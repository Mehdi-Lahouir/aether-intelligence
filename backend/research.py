from typing import Annotated
from uuid import UUID, uuid4

from fastapi import APIRouter, Header, HTTPException
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import text

from access import DB
from chat import thread

from retrieval import PREFIX
from workspace import check

Key = Annotated[str, Header(alias="Idempotency-Key", min_length=1, max_length=128)]

router = APIRouter(prefix=PREFIX, tags=["Research"])


class Research(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True, extra="forbid")
    task: str = Field(min_length=1, max_length=450, pattern=r"^[^\x00]+$")
    document_ids: set[UUID] = Field(default_factory=set, max_length=4)


def permitted(db, p, ids):
    if not ids:
        return True
    count = db.scalar(text("""
        SELECT count(*) FROM documents WHERE tenant_id=:t AND workspace_id=:w
        AND id=ANY(CAST(:ids AS uuid[]))
    """), dict(p,ids=list(ids)))
    return count == len(ids)


@router.post("/threads/{tid}/research", status_code=202)
def start(tenant_id: UUID, workspace_id: UUID, tid: UUID, key: Key, body: Research, db: DB):
    p = thread(db,tenant_id,workspace_id,tid)
    ids = sorted(body.document_ids)
    if not permitted(db,p,ids):
        raise HTTPException(404,"Document not found")
    p.update(id=uuid4(),key=key,task=body.task,ids=ids)
    created = db.scalar(text("""
        INSERT INTO research_runs(id,tenant_id,workspace_id,thread_id,owner_id,request_key,task,document_ids)
        VALUES (:id,:t,:w,:tid,actor(),:key,:task,:ids)
        ON CONFLICT (tenant_id,workspace_id,thread_id,owner_id,request_key) DO NOTHING
        RETURNING id
    """),p)
    if created:
        db.execute(text("""
            INSERT INTO messages(tenant_id,workspace_id,thread_id,id,role,body,evidence,citations)
            VALUES (:t,:w,:tid,:id,'user',:task,'{}','{}')
        """),p)
        return {"run_id":created}
    old = db.execute(text("""
        SELECT id,task,document_ids FROM research_runs WHERE tenant_id=:t AND workspace_id=:w
          AND thread_id=:tid AND owner_id=actor() AND request_key=:key
    """),p).one()
    if old.task != body.task or old.document_ids != ids:
        raise HTTPException(409,"Idempotency key already used")
    return {"run_id":old.id}


@router.get("/research/{run_id}")
def status(tenant_id: UUID, workspace_id: UUID, run_id: UUID, db: DB):
    p = check(db,tenant_id,workspace_id)
    row = db.execute(text("""
        SELECT id AS run_id,thread_id,status,steps,checkpoint->>'stage' AS stage,
               result_message_id,error_code FROM research_runs
        WHERE tenant_id=:t AND workspace_id=:w AND id=:id
    """),dict(p,id=run_id)).mappings().first()
    if not row:
        raise HTTPException(404,"Research not found")
    return row



@router.get("/threads/{tid}/research")
def runs(tenant_id: UUID, workspace_id: UUID, tid: UUID, db: DB):
    p = thread(db,tenant_id,workspace_id,tid)
    rows = db.execute(text("""
        SELECT id AS run_id,thread_id,status,steps,checkpoint->>'stage' AS stage,
               result_message_id,error_code FROM research_runs
        WHERE tenant_id=:t AND workspace_id=:w AND thread_id=:tid
        ORDER BY created_at DESC LIMIT 20
    """),p)
    return {"items": rows.mappings().all()}
