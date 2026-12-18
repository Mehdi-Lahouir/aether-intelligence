from typing import Annotated, Literal
from uuid import UUID, uuid4

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, StringConstraints
from sqlalchemy import text


from access import DB


router = APIRouter(prefix="/api/v1", tags=["Organization"])


class Named(BaseModel):
    name: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=120)]


class TenantMember(BaseModel):
    user_id: UUID
    role: Literal["admin", "member"]


class WorkspaceMember(BaseModel):
    role: Literal["admin", "editor", "reader"]
    status: Literal["active", "inactive"]


def require_tenant(db, tenant_id, admin=False):
    role = db.scalar(text("SELECT tenant_role(:t)"), {"t": tenant_id})
    if not role:
        raise HTTPException(404, "Tenant not found")
    if admin and role != "admin":
        raise HTTPException(403, "Tenant administrator required")


@router.get("/me")
def me(db: DB):
    return {"user_id": db.scalar(text("SELECT actor()"))}


@router.get("/tenants")
def tenants(db: DB):
    rows = db.execute(text("SELECT id,name,tenant_role(id) AS role FROM tenants ORDER BY id"))
    return {"items": rows.mappings().all(), "next_cursor": None}


@router.post("/tenants", status_code=201)
def create_tenant(body: Named, db: DB):
    item = {"id": uuid4(), "name": body.name}
    db.execute(text("INSERT INTO tenants VALUES (:id,:name)"), item)
    return item


@router.post("/tenants/{tenant_id}/members", status_code=201)
def add_member(tenant_id: UUID, body: TenantMember, db: DB):
    require_tenant(db, tenant_id, admin=True)
    db.execute(text("INSERT INTO tenant_members VALUES (:t,:user_id,:role)"),
               {"t": tenant_id, **body.model_dump()})
    return body


@router.get("/tenants/{tenant_id}/workspaces")
def workspaces(tenant_id: UUID, db: DB):
    require_tenant(db, tenant_id)
    rows = db.execute(text("""
        SELECT id,name,workspace_role(tenant_id,id) AS role
        FROM workspaces WHERE tenant_id=:t ORDER BY id
    """), {"t": tenant_id})
    return {"items": rows.mappings().all(), "next_cursor": None}


@router.post("/tenants/{tenant_id}/workspaces", status_code=201)
def create_workspace(tenant_id: UUID, body: Named, db: DB):
    require_tenant(db, tenant_id, admin=True)
    item = {"id": uuid4(), "name": body.name, "tenant_id": tenant_id}
    db.execute(text("INSERT INTO workspaces VALUES (:tenant_id,:id,:name)"), item)
    return item


@router.put("/tenants/{tenant_id}/workspaces/{workspace_id}/members/{user_id}")
def set_member(tenant_id: UUID, workspace_id: UUID, user_id: UUID, body: WorkspaceMember, db: DB):
    params = {"t": tenant_id, "w": workspace_id, "u": user_id, **body.model_dump()}
    # Serialize role changes before checking administrator count.
    db.execute(text("SELECT pg_advisory_xact_lock(hashtext(:key))"), {"key": str(workspace_id)})
    role = db.scalar(text("SELECT workspace_role(:t,:w)"), params)
    if not role:
        raise HTTPException(404, "Workspace not found")
    if role != "admin":
        raise HTTPException(403, "Workspace administrator required")
    if body.role != "admin" or body.status != "active":
        if not db.scalar(text("""
            SELECT EXISTS(SELECT FROM memberships WHERE tenant_id=:t AND workspace_id=:w
                AND user_id<>:u AND status='active' AND role='admin')
        """), params):
            raise HTTPException(409, "Keep at least one active administrator")
    db.execute(text("""
        INSERT INTO memberships VALUES (:t,:w,:u,:role,:status)
        ON CONFLICT (tenant_id,workspace_id,user_id)
        DO UPDATE SET role=excluded.role,status=excluded.status
    """), params)
    return {"user_id": user_id, **body.model_dump()}
