import io
import os

import urllib3
from minio import Minio
from minio.error import S3Error

BUCKET = "documents"
LIMIT = 10 * 1024 * 1024
client = Minio("storage:9000", access_key="aether",
               secret_key=os.environ["MINIO_ROOT_PASSWORD"], secure=False,
               http_client=urllib3.PoolManager(timeout=10, retries=False))


def save(key, data):
    if not client.bucket_exists(BUCKET):
        try:
            client.make_bucket(BUCKET)
        except S3Error as exc:
            if exc.code not in ("BucketAlreadyOwnedByYou", "BucketAlreadyExists"):
                raise
    client.put_object(BUCKET, key, io.BytesIO(data), len(data))


def load(key):
    response = client.get_object(BUCKET, key)
    try:
        return response.read(LIMIT+1)
    finally:
        response.close()
        response.release_conn()
