"""Snapshot PostgreSQL and the immutable object versions visible at the same instant."""
import fcntl
import hashlib
import io
import json
import os
import shutil
import subprocess
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

import psycopg
from minio import Minio

ROOT = Path("/snapshots")
BUCKET = "documents"


def client(host):
    return Minio(host+":9000", access_key="aether", secret_key=os.environ["MINIO_ROOT_PASSWORD"],
                 secure=False)


def get(storage, key):
    stream = storage.get_object(BUCKET, key)
    try:
        return stream.read()
    finally:
        stream.close()
        stream.release_conn()


def digest(file):
    with file.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def counts(db):
    return {table:db.execute("SELECT count(*) FROM "+table).fetchone()[0]
            for table in ("users","documents","versions","chunks","messages")}


def versions(db):
    return db.execute("SELECT object_key,sha256 FROM versions ORDER BY object_key")


def backup():
    storage = client("storage")
    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S.%fZ")
    work = ROOT/("pending-"+stamp)
    work.mkdir(mode=0o700)
    try:
        dump = work/"db.dump"
        with psycopg.connect() as db:
            db.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ, READ ONLY")
            snapshot = db.execute("SELECT pg_export_snapshot()").fetchone()[0]
            subprocess.run(["pg_dump","-Fc","--snapshot",snapshot,"-f",str(dump)],check=True)
            manifest = dict(rows=counts(db), checksum=digest(dump))
            for key, sha in versions(db):
                data = get(storage,key)
                if hashlib.sha256(data).hexdigest()!=sha:
                    raise ValueError("Source checksum mismatch")
                (work/sha).write_bytes(data)
        (work/"manifest.json").write_text(json.dumps(manifest))
        work.rename(ROOT/stamp)
        print("Snapshot complete",stamp,manifest["rows"])
        for old in sorted(ROOT.glob("20*T*Z"))[:-7]:
            shutil.rmtree(old)
    finally:
        if work.exists():
            shutil.rmtree(work)


def restore():
    if os.environ["PGHOST"]!="drill-db":
        raise RuntimeError("Only isolated restore targets allowed")
    storage = client("drill-storage")
    folder = max(ROOT.glob("20*T*Z"))
    manifest = json.loads((folder/"manifest.json").read_text())
    dump = folder/"db.dump"
    if digest(dump)!=manifest["checksum"]:
        raise ValueError("Dump checksum mismatch")
    with psycopg.connect() as db:
        db.execute("CREATE ROLE aether_app NOLOGIN")
        db.execute("CREATE ROLE aether_worker NOLOGIN")
    subprocess.run(["pg_restore","-1","-d","aether",str(dump)],check=True)
    storage.make_bucket(BUCKET)
    with psycopg.connect() as db:
        if counts(db)!=manifest["rows"]:
            raise ValueError("Row count mismatch")
        for key, sha in versions(db):
            data = (folder/sha).read_bytes()
            storage.put_object(BUCKET,key,io.BytesIO(data),len(data))
            if hashlib.sha256(get(storage,key)).hexdigest()!=sha:
                raise ValueError("Restored object checksum mismatch")
        db.execute("SELECT embedding <=> embedding FROM chunks WHERE embedding IS NOT NULL LIMIT 1")
    print("Verified restore",folder.name,manifest["rows"])


if __name__=="__main__":
    os.umask(0o077)
    if sys.argv[1]=="restore":
        restore()
    else:
        while True:
            with (ROOT/".lock").open("a") as lock:
                fcntl.flock(lock, fcntl.LOCK_EX)
                backup()
            if sys.argv[1]!="daily":
                break
            time.sleep(86400)
