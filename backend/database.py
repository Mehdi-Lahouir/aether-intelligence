from sqlalchemy import create_engine

engine = create_engine(
    "postgresql+psycopg://", pool_timeout=2, pool_pre_ping=True,
    connect_args={"connect_timeout": 2, "options": "-c statement_timeout=2000"},
)
