import hashlib
from time import monotonic
from typing import Annotated
from uuid import UUID

from fastapi import Depends, HTTPException, Request
from fastapi.security import APIKeyHeader
from sqlalchemy import Connection, text
from sqlalchemy.exc import IntegrityError

import limits
from auth import authenticate, oauth
from database import engine

api_header = APIKeyHeader(name="X-API-Key", auto_error=False)


def digest(secret):
    return hashlib.sha256(secret.encode()).digest()


def session(request, actor=None, secret=None, scope=None):
    start = monotonic()
    t = request.path_params.get("tenant_id")
    w = request.path_params.get("workspace_id")
    key_id = None
    try:
        with engine.begin() as db:
            if secret:
                result = db.execute(text("SELECT * FROM resolve_key(:t,:w,:d)"),
                                    {"t": t, "w": w, "d": digest(secret)}).first()
                if not result:
                    raise HTTPException(401, "Invalid workspace key")
                actor, key_id, permissions = result
                if scope not in permissions:
                    raise HTTPException(403, "Missing key scope")
            limits.consume(f"user:{actor}", limits.USER_LIMIT)
            db.execute(text("SELECT set_config('app.actor', :id, true)"), {"id": str(actor)})
            db.execute(text("INSERT INTO users VALUES (actor()) ON CONFLICT DO NOTHING"))
            if t and db.scalar(text("SELECT tenant_role(:t)"), {"t": t}):
                limits.consume(f"tenant:{t}", limits.TENANT_LIMIT)
            yield db
            if w:
                db.execute(text("""
                    INSERT INTO usage_events(tenant_id,workspace_id,actor_id,key_id,operation,latency_ms)
                    VALUES (:t,:w,actor(),:key,:operation,:ms)
                """), {"t": t, "w": w, "key": key_id, "operation": request.scope["route"].name,
                       "ms": round((monotonic()-start)*1000)})
    except IntegrityError as exc:
        if exc.orig.sqlstate == "23503":
            raise HTTPException(404, "Member not found") from None
        raise HTTPException(409, "Already exists") from None


def transaction(request: Request, actor: UUID = Depends(authenticate)):
    if "X-API-Key" in request.headers:
        raise HTTPException(403, "Use a user token only")
    yield from session(request, actor=actor)


def read_access(scope):
    def authorize(request: Request, tenant_id: UUID, workspace_id: UUID,
                  secret: str | None = Depends(api_header), token: str | None = Depends(oauth)):
        if secret and request.headers.get("authorization"):
            raise HTTPException(400, "Provide one credential")
        actor = None if secret else authenticate(token)
        yield from session(request, actor, secret, scope)
    return authorize


# Commit before sending success so immediate follow-up requests see the new rows.
DB = Annotated[Connection, Depends(transaction, scope="function")]
