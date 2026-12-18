import hashlib
import json
from pathlib import Path
from typing import Annotated, Literal
from uuid import UUID, uuid4

from fastapi import APIRouter, Form, Header, HTTPException, UploadFile
from minio.error import MinioException
from pydantic import BaseModel, Field
from sqlalchemy import text
from urllib3.exceptions import HTTPError

import objects
from telemetry import span
from access import DB
from workspace import check

router = APIRouter(prefix="/api/v1/tenants/{tenant_id}/workspaces/{workspace_id}", tags=["Documents"])
Key = Annotated[str, Header(alias="Idempotency-Key", min_length=1, max_length=128)]
WHERE = "tenant_id=:t AND workspace_id=:w"


class Reprocess(BaseModel):
    version_id: UUID


class Access(BaseModel):
    visibility: Literal["restricted", "workspace"]
    reader_ids: set[UUID] = Field(default_factory=set, max_length=500)


def editable(db, t, w, doc=None):
    p = check(db, t, w)
    role = db.scalar(text("SELECT workspace_role(:t,:w)"), p)
    if role == "reader":
        raise HTTPException(403, "Editor required")
    if doc:
        p["d"] = doc
        owner = db.scalar(text(f"SELECT owner_id=actor() FROM documents WHERE {WHERE} AND id=:d"), p)
        if owner is None:
            raise HTTPException(404, "Document not found")
        if not owner and role != "admin":
            raise HTTPException(403, "Owner or administrator required")
    return p


def read_upload(file):
    kind = Path(file.filename or "").suffix.lower()[1:]
    if kind not in ("pdf","docx","txt","csv","xlsx"):
        raise HTTPException(415, "Unsupported extension")
    data = file.file.read(objects.LIMIT+1)
    if len(data) > objects.LIMIT:
        raise HTTPException(413, "File exceeds 10 MiB")
    if not data:
        raise HTTPException(422, "Empty file")
    signature = {"pdf": b"%PDF-", "docx": b"PK\x03\x04", "xlsx": b"PK\x03\x04"}.get(kind)
    if (signature and not data.startswith(signature)) or (not signature and b"\0" in data):
        raise HTTPException(415, "File does not match extension")
    return kind, data


def submit(db, t, w, key, file=None, title=None, doc=None, version=None):
    # Serialize grant changes, version allocation and replay checks in this workspace.
    db.execute(text("SELECT pg_advisory_xact_lock(hashtext(:key))"), {"key": str(w)})
    p = editable(db, t, w, doc)
    kind, data = read_upload(file) if file else (None, b"")
    sha = hashlib.sha256(data).hexdigest()
    operation = "create" if not doc else ("reprocess:" if version else "replace:")+str(doc)
    fingerprint = hashlib.sha256(json.dumps([title, kind, sha, str(version)]).encode()).hexdigest()
    p.update(op=operation, key=key, fp=fingerprint)
    prior = db.execute(text(f"""
        SELECT document_id,version_id,id AS ingestion_id,fingerprint FROM ingestions
        WHERE {WHERE} AND actor_id=actor() AND operation=:op AND request_key=:key
    """), p).mappings().first()
    if prior:
        if prior.fingerprint != fingerprint:
            raise HTTPException(409, "Idempotency key already used")
        return {k:v for k,v in prior.items() if k != "fingerprint"}
    p.update(d=doc or uuid4(), v=version or uuid4(), j=uuid4())
    if not doc:
        if not title.strip() or "\0" in title:
            raise HTTPException(422, "Invalid title")
        db.execute(text("""
            INSERT INTO documents(tenant_id,workspace_id,id,owner_id,title)
            VALUES (:t,:w,:d,actor(),:title)
        """), {**p, "title": title.strip()})
    if version:
        if not db.scalar(text(f"SELECT 1 FROM versions WHERE {WHERE} AND document_id=:d AND id=:v"), p):
            raise HTTPException(404, "Version not found")
    else:
        path = f"{t}/{w}/{p['d']}/{p['v']}"
        try:
            objects.save(path, data)
        except (MinioException, HTTPError, OSError):
            raise HTTPException(503, "Object storage unavailable") from None
        db.execute(text(f"""
            INSERT INTO versions(tenant_id,workspace_id,document_id,id,number,object_key,format,sha256,size_bytes)
            SELECT :t,:w,:d,:v,coalesce(max(number),0)+1,:path,:kind,:sha,:size
            FROM versions WHERE {WHERE} AND document_id=:d
        """), {**p, "path":path, "kind":kind, "sha":sha, "size":len(data)})
    db.execute(text("""
        INSERT INTO ingestions(id,tenant_id,workspace_id,document_id,version_id,actor_id,
                               operation,request_key,fingerprint)
        VALUES (:j,:t,:w,:d,:v,actor(),:op,:key,:fp)
    """), p)
    db.execute(text(f"UPDATE documents SET requested_id=:j WHERE {WHERE} AND id=:d"), p)
    span("ingestion_submitted", job_id=str(p["j"]))
    return {"document_id":p["d"], "version_id":p["v"], "ingestion_id":p["j"]}


@router.post("/documents", status_code=202)
def upload(tenant_id: UUID, workspace_id: UUID, key: Key, db: DB, file: UploadFile,
           title: Annotated[str, Form(min_length=1, max_length=200)]):
    return submit(db, tenant_id, workspace_id, key, file, title)


@router.post("/documents/{doc}/versions", status_code=202)
def replace(tenant_id: UUID, workspace_id: UUID, doc: UUID, key: Key, db: DB, file: UploadFile):
    return submit(db, tenant_id, workspace_id, key, file, doc=doc)


@router.post("/documents/{doc}/reprocess", status_code=202)
def reprocess(tenant_id: UUID, workspace_id: UUID, doc: UUID, key: Key, db: DB, body: Reprocess):
    return submit(db, tenant_id, workspace_id, key, doc=doc, version=body.version_id)


@router.get("/documents")
def documents(tenant_id: UUID, workspace_id: UUID, db: DB, cursor: UUID | None = None):
    p = check(db, tenant_id, workspace_id)
    rows = db.execute(text(f"""
        SELECT id,title,owner_id,visibility,requested_id,active_id,
          (SELECT status FROM ingestions WHERE ingestions.id=documents.requested_id) AS status,
          (SELECT chunk_count FROM ingestions WHERE ingestions.id=documents.requested_id) AS chunk_count,
          (SELECT count(*) FROM chunks WHERE ingestion_id=documents.requested_id
           AND embedding IS NOT NULL) AS embedded_count,
          (SELECT count(*) FROM chunks WHERE ingestion_id=documents.requested_id
           AND multilingual IS NOT NULL) AS multilingual_count
        FROM documents
        WHERE {WHERE} AND id>:cursor ORDER BY id LIMIT 51
    """), {**p, "cursor":cursor or UUID(int=0)}).mappings().all()
    return {"items": rows[:50], "next_cursor":rows[49].id if len(rows)>50 else None}


@router.get("/documents/{doc}/versions")
def versions(tenant_id: UUID, workspace_id: UUID, doc: UUID, db: DB):
    p = check(db, tenant_id, workspace_id)
    return {"items": db.execute(text(f"""
        SELECT id,number,format,size_bytes,created_at FROM versions WHERE {WHERE}
        AND document_id=:d ORDER BY number DESC
    """), {**p,"d":doc}).mappings().all()}


@router.get("/ingestions/{job}")
def status(tenant_id: UUID, workspace_id: UUID, job: UUID, db: DB):
    p = check(db, tenant_id, workspace_id)
    row = db.execute(text(f"""
        SELECT id,document_id,version_id,status,attempt,error_code,chunk_count,
               (SELECT count(*) FROM chunks c WHERE c.ingestion_id=ingestions.id
                AND c.embedding IS NOT NULL) AS embedded_count
        FROM ingestions
        WHERE {WHERE} AND id=:j
    """), {**p,"j":job}).mappings().first()
    if not row:
        raise HTTPException(404, "Ingestion not found")
    return row


@router.put("/documents/{doc}/access")
def grant(tenant_id: UUID, workspace_id: UUID, doc: UUID, db: DB, body: Access):
    db.execute(text("SELECT pg_advisory_xact_lock(hashtext(:key))"), {"key":str(workspace_id)})
    p = editable(db, tenant_id, workspace_id, doc)
    p.update(ids=list(body.reader_ids), visibility=body.visibility)
    if not db.scalar(text("SELECT valid_readers(:t,:w,CAST(:ids AS uuid[]))"), p):
        raise HTTPException(404, "Unknown reader")
    db.execute(text(f"UPDATE documents SET visibility=:visibility,readers=:ids WHERE {WHERE} AND id=:d"), p)
    return body


@router.delete("/documents/{doc}", status_code=204)
def remove(tenant_id: UUID, workspace_id: UUID, doc: UUID, db: DB):
    p = editable(db, tenant_id, workspace_id, doc)
    if not db.scalar(text("SELECT hide_document(:t,:w,:d)"), p):
        raise HTTPException(404, "Document not found")
