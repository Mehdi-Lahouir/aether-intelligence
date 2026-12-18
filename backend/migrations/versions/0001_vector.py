"""Enable vector storage before adding tenant tables."""
from alembic import op

revision = "0001"
down_revision = None


def upgrade():
    op.execute("CREATE EXTENSION IF NOT EXISTS vector")


def downgrade():
    # Keep the shared extension and its dependent data.
    pass
