import os
import time
from urllib.request import urlopen

import pika
from prometheus_client import Gauge, start_http_server
from sqlalchemy import text

from database import engine

age = Gauge("aether_pending_seconds", "Age of oldest unfinished ingestion")
dead = Gauge("aether_dead_letters", "Queued dead letters")
ready = Gauge("aether_ready", "Dependency probe succeeded", ["service"])


def queue():
    connection = pika.BlockingConnection(pika.ConnectionParameters(
        "broker", credentials=pika.PlainCredentials("aether", os.environ["RABBITMQ_DEFAULT_PASS"]),
        socket_timeout=3, stack_timeout=5, blocked_connection_timeout=3))
    try:
        dead.set(connection.channel().queue_declare("aether.ingest.dead", passive=True).method.message_count)
    finally:
        connection.close()


def database():
    with engine.connect() as db:
        age.set(db.scalar(text("""
            SELECT coalesce(extract(epoch FROM now()-min(created_at)),0)
            FROM ingestions WHERE status IN ('queued','running')
        """)))


def probe(name, check):
    try:
        check()
    except Exception:
        ready.labels(name).set(0)
    else:
        ready.labels(name).set(1)


if __name__ == "__main__":
    start_http_server(9100)
    while True:
        probe("database", database)
        probe("broker", queue)
        for name, endpoint in {"api":"api:8000/api/v1/health/ready","embed":"embed:8080/health",
                               "chat":"chat:8080/health","storage":"storage:9000/minio/health/ready",
                               "writer":"writer:8080/health","multilingual":"multilingual:8080/health",
                               "keycloak":"keycloak:8080/realms/aether"}.items():
            probe(name, lambda: urlopen("http://"+endpoint, timeout=3).close())
        time.sleep(10)
