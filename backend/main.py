import logging


from fastapi import FastAPI, Request, Response
from fastapi.responses import JSONResponse
from objects import LIMIT
from limits import cache
from redis.exceptions import RedisError
from sqlalchemy import text
from sqlalchemy.exc import SQLAlchemyError

from database import engine
from research import router as research_router
from chat import router as chat_router
from retrieval import router as retrieval_router
from documents import router as documents_router
from organizations import router
from workspace import router as workspace_router

app = FastAPI(title="Aether Intelligence", swagger_ui_init_oauth={
    "clientId": "aether-web",
    "usePkceWithAuthorizationCodeGrant": True,
    "scopes": "openid email",
})
app.include_router(router)
app.include_router(research_router)
app.include_router(retrieval_router)
app.include_router(chat_router)
app.include_router(documents_router)
app.include_router(workspace_router)
logger = logging.getLogger("uvicorn.error")


@app.middleware("http")
async def bound_multipart(request: Request, call_next):
    # Reject oversized requests before the framework spools multipart files.
    if request.headers.get("content-type", "").lower().strip().startswith("multipart/"):
        size = request.headers.get("content-length", "")
        if not size.isdecimal() or len(size) > 15:
            return JSONResponse({"detail":"Content-Length required"}, status_code=411)
        if int(size) > LIMIT + 65536:
            return JSONResponse({"detail":"Multipart request too large"}, status_code=413)
    return await call_next(request)


@app.get("/api/v1/health/live")
def live():
    return {"status": "alive"}


def database_ready():
    with engine.connect() as connection:
        connection.execute(text("SELECT '[1]'::vector"))


@app.get("/api/v1/health/ready")
def ready(response: Response):
    for name, check in (("postgres", database_ready), ("redis", cache.ping)):
        try:
            check()
        except (SQLAlchemyError, RedisError):
            logger.warning("event=dependency_unavailable service=%s", name)
            response.status_code = 503
            return {"status": "unavailable"}
    return {"status": "ready"}
