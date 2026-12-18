import os

from alembic import context
from psycopg import sql
from sqlalchemy import create_engine, text

with create_engine("postgresql+psycopg://").begin() as connection:
    # Bootstrap the local API login separately from the migration owner.
    if not connection.scalar(text("SELECT 1 FROM pg_roles WHERE rolname='aether_app'")):
        raw = connection.connection.driver_connection
        raw.execute(sql.SQL("CREATE ROLE aether_app LOGIN PASSWORD {}").format(
            sql.Literal(os.environ["APP_PASSWORD"])
        ))
    if not connection.scalar(text("SELECT 1 FROM pg_roles WHERE rolname='aether_worker'")):
        raw = connection.connection.driver_connection
        raw.execute(sql.SQL("CREATE ROLE aether_worker LOGIN PASSWORD {}").format(
            sql.Literal(os.environ["WORKER_PASSWORD"])
        ))
    context.configure(connection=connection)
    context.run_migrations()
