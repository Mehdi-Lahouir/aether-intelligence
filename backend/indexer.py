"""Continuously backfill active chunks, including documents predating M4."""
import json
import logging
import time

from sqlalchemy import text

from database import engine
from providers import embed


def index_one(multilingual=False):
    column = "multilingual" if multilingual else "embedding"
    with engine.begin() as db:
        item = db.execute(text(f"""
            SELECT c.id,c.body FROM chunks c JOIN documents d
              ON (c.tenant_id,c.workspace_id,c.document_id,c.ingestion_id)=
                 (d.tenant_id,d.workspace_id,d.id,d.active_id)
            WHERE c.{column} IS NULL AND d.deleted_at IS NULL
            ORDER BY c.id FOR UPDATE OF c SKIP LOCKED LIMIT 1
        """)).first()
        if not item:
            return False
        vector = embed(item.body, prefix="passage: " if multilingual else "")
        db.execute(text(f"UPDATE chunks SET {column}=CAST(:vector AS vector) WHERE id=:id"),
                   {"vector":json.dumps(vector),"id":item.id})
    return True


def run(multilingual):
    while True:
        try:
            if not index_one(multilingual):
                time.sleep(1)
        except Exception as exc:
            logging.warning("Index retry after %s", type(exc).__name__)
            time.sleep(5)


if __name__ == "__main__":
    from threading import Thread
    Thread(target=run, args=(True,), daemon=True).start()
    run(False)
