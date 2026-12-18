"""Run as worker or relay. The ingestion row is also the transactional outbox."""
import hashlib
import json
import logging
import os
import subprocess
import sys
import time
from uuid import UUID

import pika
from sqlalchemy import text

import objects
from database import engine

QUEUE = "aether.ingest"
DEAD = QUEUE + ".dead"
MAX_ATTEMPTS = 3
log = logging.getLogger("ingest")


def dispatch(channel):
    with engine.begin() as db:
        row = db.execute(text("""
            SELECT id,status,attempt FROM ingestions
            WHERE dispatch_at<=now() OR (status='running' AND lease_until<=now())
            ORDER BY dispatch_at NULLS FIRST FOR UPDATE SKIP LOCKED LIMIT 1
        """)).first()
        if not row:
            return False
        failed = row.status == "failed" or row.attempt >= MAX_ATTEMPTS
        channel.basic_publish("", DEAD if failed else QUEUE, str(row.id).encode(),
                              properties=pika.BasicProperties(delivery_mode=2), mandatory=True)
        db.execute(text("""
            UPDATE ingestions SET dispatch_at=NULL,lease_until=NULL,status=:status,
                error_code=CASE WHEN :failed THEN coalesce(error_code,'lease_expired') END
            WHERE id=:id
        """), {"id":row.id,"status":"failed" if failed else "queued","failed":failed})
    return True


def claim(job):
    with engine.begin() as db:
        return db.execute(text("""
            UPDATE ingestions j SET status='running',attempt=attempt+1,
              lease_until=now()+interval '90 seconds',dispatch_at=NULL
            FROM versions v WHERE j.id=:id AND j.status='queued'
              AND (j.dispatch_at IS NULL OR j.dispatch_at<=now())
              AND (j.tenant_id,j.workspace_id,j.document_id,j.version_id)=
                  (v.tenant_id,v.workspace_id,v.document_id,v.id)
            RETURNING j.id,j.tenant_id,j.workspace_id,j.document_id,j.attempt,
                      v.object_key,v.sha256,v.format
        """), {"id":job}).mappings().first()


def fail(job, code):
    terminal = code == "invalid_document" or job.attempt >= MAX_ATTEMPTS
    with engine.begin() as db:
        db.execute(text("""
            UPDATE ingestions SET status=:status,error_code=:code,lease_until=NULL,
              dispatch_at=now()+:delay*interval '1 second'
            WHERE id=:id AND status='running' AND attempt=:attempt
        """), dict(job, code=code, status="failed" if terminal else "queued",
                   delay=0 if terminal else 2**job.attempt))


def finish(job, chunks):
    with engine.begin() as db:
        updated = db.execute(text("""
            UPDATE ingestions SET status='ready',chunk_count=:count,lease_until=NULL,error_code=NULL
            WHERE id=:id AND status='running' AND attempt=:attempt
        """), dict(job, count=len(chunks)))
        if not updated.rowcount:
            return
        db.execute(text("""
            INSERT INTO chunks(tenant_id,workspace_id,document_id,ingestion_id,ordinal,locator,body)
            SELECT :tenant_id,:workspace_id,:document_id,:id,ord-1,item->0,item->>1
              FROM jsonb_array_elements(CAST(:payload AS jsonb)) WITH ORDINALITY AS x(item,ord)
        """), dict(job, payload=json.dumps(chunks)))
        db.execute(text("""
            UPDATE documents SET active_id=:id WHERE tenant_id=:tenant_id AND workspace_id=:workspace_id
              AND id=:document_id AND requested_id=:id AND deleted_at IS NULL
        """), job)


def process(job_id):
    job = claim(job_id)
    if not job:
        return
    log.info("event=ingest_start job=%s", job_id)
    try:
        data = objects.load(job.object_key)
        if hashlib.sha256(data).hexdigest() != job.sha256:
            raise OSError("checksum mismatch")
        parsed = subprocess.run([sys.executable, "-I", "/app/parse_file.py", job.format],
                                input=data, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                                timeout=25, check=True, env={"OPENBLAS_NUM_THREADS":"1"})
        finish(job, json.loads(parsed.stdout))
        log.info("event=ingest_finish job=%s", job_id)
    except (subprocess.SubprocessError, json.JSONDecodeError):
        log.warning("event=invalid_document job=%s", job_id)
        fail(job, "invalid_document")
    except Exception as exc:
        log.warning("job=%s failure=%s", job_id, type(exc).__name__)
        fail(job, "processing_error")


def run(relay):
    connection = pika.BlockingConnection(pika.ConnectionParameters(
        "broker", credentials=pika.PlainCredentials("aether", os.environ["RABBITMQ_DEFAULT_PASS"]),
        heartbeat=120, blocked_connection_timeout=15))
    try:
        channel = connection.channel()
        for name in (DEAD, QUEUE):
            channel.queue_declare(queue=name, durable=True)
        channel.confirm_delivery()
        while True:
            if relay:
                if not dispatch(channel):
                    connection.sleep(0.5)
            else:
                method, _, body = channel.basic_get(QUEUE)
                if method is None:
                    connection.sleep(0.5)
                    continue
                try:
                    job_id = UUID(body.decode())
                except ValueError:
                    channel.basic_reject(method.delivery_tag, requeue=False)
                    continue
                process(job_id)
                channel.basic_ack(method.delivery_tag)
    finally:
        if connection.is_open:
            connection.close()


if __name__ == "__main__":
    logging.basicConfig(level=logging.WARNING)
    log.setLevel(logging.INFO)
    while True:
        try:
            run("relay" in sys.argv)
        except Exception as exc:
            log.warning("reconnecting after %s", type(exc).__name__)
            time.sleep(3)
