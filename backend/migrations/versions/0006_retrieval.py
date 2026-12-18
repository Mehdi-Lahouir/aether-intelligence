"""MiniLM vectors, lexical search and private evidence-backed conversations."""
from alembic import op

revision = "0006"
down_revision = "0005"


def upgrade():
    op.execute("""
        ALTER TABLE chunks ADD COLUMN embedding vector(384),
            ADD COLUMN search_vector tsvector GENERATED ALWAYS AS
                (to_tsvector('english',body)) STORED;
        CREATE INDEX chunks_fts ON chunks USING gin(search_vector);
        CREATE INDEX chunks_pending ON chunks(id) WHERE embedding IS NULL;
        GRANT SELECT, UPDATE(embedding) ON chunks TO aether_worker;

        CREATE TABLE threads (
            tenant_id uuid,workspace_id uuid,id uuid,owner_id uuid NOT NULL,title text NOT NULL,
            created_at timestamptz NOT NULL DEFAULT now(),
            PRIMARY KEY(tenant_id,workspace_id,id),
            FOREIGN KEY(tenant_id,workspace_id,owner_id) REFERENCES memberships
        );
        CREATE TABLE messages (
            tenant_id uuid,workspace_id uuid,thread_id uuid,id uuid,
            sequence bigint GENERATED ALWAYS AS IDENTITY,
            role text NOT NULL CHECK(role IN ('user','assistant')),body text NOT NULL,
            evidence uuid[] NOT NULL,citations uuid[] NOT NULL,provider text,
            created_at timestamptz NOT NULL DEFAULT clock_timestamp(),
            PRIMARY KEY(tenant_id,workspace_id,thread_id,id),
            FOREIGN KEY(tenant_id,workspace_id,thread_id) REFERENCES threads,
            CHECK(citations <@ evidence)
        );
        ALTER TABLE threads ENABLE ROW LEVEL SECURITY;
        ALTER TABLE threads FORCE ROW LEVEL SECURITY;
        ALTER TABLE messages ENABLE ROW LEVEL SECURITY;
        ALTER TABLE messages FORCE ROW LEVEL SECURITY;
        GRANT SELECT, INSERT ON threads,messages TO aether_app;
        CREATE POLICY mine ON threads TO aether_app USING (
            owner_id=actor() AND workspace_role(tenant_id,workspace_id) IS NOT NULL);
        CREATE POLICY mine ON messages TO aether_app USING (
            EXISTS(SELECT FROM threads t WHERE (t.tenant_id,t.workspace_id,t.id)=
            (messages.tenant_id,messages.workspace_id,messages.thread_id)))
            WITH CHECK (EXISTS(SELECT FROM threads t WHERE (t.tenant_id,t.workspace_id,t.id)=
            (messages.tenant_id,messages.workspace_id,messages.thread_id)));
    """)


def downgrade():
    op.execute("""
        DROP TABLE messages,threads;
        REVOKE SELECT ON chunks FROM aether_worker;
        ALTER TABLE chunks DROP COLUMN embedding,DROP COLUMN search_vector;
    """)
