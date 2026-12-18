import secrets
from typing import Annotated, Literal
from uuid import UUID, uuid4

from fastapi import APIRouter, Depends, HTTPException, Query, Response
from pydantic import AwareDatetime, BaseModel, Field, FutureDatetime
from sqlalchemy import Connection, text

from access import DB, digest, read_access

router = APIRouter(prefix="/api/v1/tenants/{tenant_id}/workspaces/{workspace_id}", tags=["Workspace"])
Scope = Literal["workspace:read", "usage:read", "audit:read"]
Cursor = Annotated[int | None, Query(gt=0, le=9223372036854775807)]
Limit = Annotated[int, Query(ge=1, le=100)]


class NewKey(BaseModel):
    scopes: set[Scope] = Field(min_length=1)
    expires_at: Annotated[AwareDatetime, FutureDatetime]


def check(db, tenant_id, workspace_id, admin=False):
    params = {"t": tenant_id, "w": workspace_id}
    role = db.scalar(text("SELECT workspace_role(:t,:w)"), params)
    if not role:
        raise HTTPException(404, "Workspace not found")
    if admin and role != "admin":
        raise HTTPException(403, "Workspace administrator required")
    return params


@router.get("")
def workspace(tenant_id: UUID, workspace_id: UUID,
              db: Connection = Depends(read_access("workspace:read"), scope="function")):
    params = check(db, tenant_id, workspace_id)
    return db.execute(text("""
        SELECT id,name,workspace_role(tenant_id,id) AS role FROM workspaces
        WHERE tenant_id=:t AND id=:w
    """), params).mappings().one()


@router.post("/keys", status_code=201)
def issue_key(tenant_id: UUID, workspace_id: UUID, body: NewKey, db: DB, response: Response):
    # Serialize issuance against membership removal.
    db.execute(text("SELECT pg_advisory_xact_lock(hashtext(:key))"), {"key": str(workspace_id)})
    params = check(db, tenant_id, workspace_id, admin=bool(body.scopes - {"workspace:read"}))
    secret = "aeth_" + secrets.token_urlsafe(32)
    key_id = uuid4()
    db.execute(text("""
        INSERT INTO api_keys(id,tenant_id,workspace_id,issuer_id,digest,scopes,expires_at)
        VALUES (:id,:t,:w,actor(),:digest,:scopes,:expires)
    """), {**params, "id": key_id, "digest": digest(secret), "scopes": sorted(body.scopes),
           "expires": body.expires_at})
    response.headers["Cache-Control"] = "no-store"
    return {"id": key_id, "secret": secret}


@router.get("/keys")
def list_keys(tenant_id: UUID, workspace_id: UUID, db: DB):
    params = check(db, tenant_id, workspace_id)
    rows = db.execute(text("""
        SELECT id,issuer_id,scopes,created_at,expires_at,revoked_at FROM api_keys
        WHERE tenant_id=:t AND workspace_id=:w ORDER BY created_at DESC
    """), params)
    return {"items": rows.mappings().all()}


@router.delete("/keys/{key_id}", status_code=204)
def revoke_key(tenant_id: UUID, workspace_id: UUID, key_id: UUID, db: DB):
    params = check(db, tenant_id, workspace_id)
    result = db.execute(text("""
        UPDATE api_keys SET revoked_at=now()
        WHERE tenant_id=:t AND workspace_id=:w AND id=:id AND revoked_at IS NULL
    """), {**params, "id": key_id})
    if not result.rowcount:
        raise HTTPException(404, "Active key not found")


def events(db, table, tenant_id, workspace_id, cursor, limit):
    params = check(db, tenant_id, workspace_id, admin=True)
    rows = db.execute(text(f"""
        SELECT * FROM {table} WHERE tenant_id=:t AND workspace_id=:w AND id<:before
        ORDER BY id DESC LIMIT :size
    """), {**params, "before": cursor or 9223372036854775807, "size": limit+1}).mappings().all()
    return {"items": rows[:limit], "next_cursor": rows[limit-1].id if len(rows)>limit else None}


@router.get("/audit")
def audit(tenant_id: UUID, workspace_id: UUID, cursor: Cursor = None, limit: Limit = 50,
          db: Connection = Depends(read_access("audit:read"), scope="function")):
    return events(db, "audit_events", tenant_id, workspace_id, cursor, limit)


@router.get("/usage")
def usage(tenant_id: UUID, workspace_id: UUID, cursor: Cursor = None, limit: Limit = 50,
          db: Connection = Depends(read_access("usage:read"), scope="function")):
    return events(db, "usage_events", tenant_id, workspace_id, cursor, limit)
