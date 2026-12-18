"""Use a fresh vector space for the matching XLM-R tokenizer and E5 model."""
from alembic import op

revision = "0009"
down_revision = "0008"


def upgrade():
    op.execute("""
        ALTER TABLE chunks ADD COLUMN e5_embedding vector(384);
        GRANT UPDATE(e5_embedding) ON chunks TO aether_worker;
        CREATE INDEX e5_pending ON chunks(id) WHERE e5_embedding IS NULL;
    """)


def downgrade():
    op.execute("ALTER TABLE chunks DROP COLUMN e5_embedding")
