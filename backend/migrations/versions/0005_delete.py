"""Allow a checked soft delete without exposing tombstones to app SELECT policies."""
from alembic import op

revision = "0005"
down_revision = "0004"


def upgrade():
    op.execute("""
        REVOKE UPDATE(deleted_at) ON documents FROM aether_app;
        CREATE FUNCTION hide_document(t uuid,w uuid,d uuid) RETURNS boolean
        LANGUAGE sql SECURITY DEFINER SET search_path=pg_catalog,public AS $$
            UPDATE documents SET deleted_at=now()
            WHERE tenant_id=t AND workspace_id=w AND id=d AND deleted_at IS NULL
              AND (workspace_role(t,w)='admin' OR (owner_id=actor() AND workspace_role(t,w)='editor'))
            RETURNING true
        $$;
        REVOKE ALL ON FUNCTION hide_document(uuid,uuid,uuid) FROM PUBLIC;
        GRANT EXECUTE ON FUNCTION hide_document(uuid,uuid,uuid) TO aether_app;
    """)


def downgrade():
    op.execute("""
        DROP FUNCTION hide_document(uuid,uuid,uuid);
        GRANT UPDATE(deleted_at) ON documents TO aether_app;
    """)
