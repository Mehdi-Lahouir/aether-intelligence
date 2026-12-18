"""Keep multilingual E5 vectors separate from MiniLM during online backfill."""
from alembic import op

revision = "0008"
down_revision = "0007"


def upgrade():
    op.execute("""
        ALTER TABLE chunks ADD COLUMN multilingual vector(384);
        GRANT UPDATE(multilingual) ON chunks TO aether_worker;
        CREATE INDEX multilingual_pending ON chunks(id) WHERE multilingual IS NULL;
    """)


def downgrade():
    op.execute("ALTER TABLE chunks DROP COLUMN multilingual")
