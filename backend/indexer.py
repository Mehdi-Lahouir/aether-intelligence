"""Continuously backfill active chunks, including documents predating M4."""
import json
import logging
import time

from sqlalchemy import text

from database import engine
from providers import embed


def index_one():
    with engine.begin() as db:
        item = db.execute(text("""
            SELECT c.id,c.body FROM chunks c JOIN documents d
              ON (c.tenant_id,c.workspace_id,c.document_id,c.ingestion_id)=
                 (d.tenant_id,d.workspace_id,d.id,d.active_id)
            WHERE c.embedding IS NULL AND d.deleted_at IS NULL
            ORDER BY c.id FOR UPDATE OF c SKIP LOCKED LIMIT 1
        """)).first()
        if not item:
            return False
        vector = embed(item.body)
        db.execute(text("UPDATE chunks SET embedding=CAST(:vector AS vector) WHERE id=:id"),
                   {"vector":json.dumps(vector),"id":item.id})
    return True


if __name__ == "__main__":
    while True:
        try:
            if not index_one():
                time.sleep(1)
        except Exception as exc:
            logging.warning("Index retry after %s", type(exc).__name__)
            time.sleep(5)
