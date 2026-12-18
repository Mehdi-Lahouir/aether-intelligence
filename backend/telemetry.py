"""Single-process metrics and structured spans with no request content."""
import json
import logging
import time
from contextlib import contextmanager
from contextvars import ContextVar
from uuid import uuid4

from prometheus_client import Counter, Histogram

trace = ContextVar("trace", default=None)
requests = Histogram("aether_http_seconds", "HTTP duration", ["route", "status"])
models = Counter("aether_model_calls", "Inference calls", ["model", "result"])
for model in ("embed", "selector"):
    models.labels(model, "error")


def span(event, **fields):
    logging.getLogger("uvicorn.error").info(json.dumps(dict(event=event, trace_id=trace.get(), **fields)))


@contextmanager
def model_call(model):
    start = time.monotonic()
    result = "error"
    try:
        yield
        result = "ok"
    finally:
        models.labels(model, result).inc()
        span("model", model=model, result=result, ms=round((time.monotonic()-start)*1000, 2))


async def observe(request, call_next):
    token = trace.set(uuid4().hex)
    start = time.monotonic()
    status = 500
    try:
        response = await call_next(request)
        status = response.status_code
        response.headers["X-Trace-ID"] = trace.get()
        return response
    finally:
        route = getattr(request.scope.get("route"), "path", "unmatched")
        elapsed = time.monotonic()-start
        requests.labels(route, str(status)).observe(elapsed)
        span("http", route=route, status=status, ms=round(elapsed*1000, 2))
        trace.reset(token)
