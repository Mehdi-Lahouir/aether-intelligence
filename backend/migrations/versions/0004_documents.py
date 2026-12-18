"""Private documents and durable ingestion jobs."""
from alembic import op

revision = "0004"
down_revision = "0003"


def upgrade():
    op.execute("""
    CREATE TABLE documents (
        tenant_id uuid, workspace_id uuid, id uuid, owner_id uuid NOT NULL,
        title text NOT NULL, visibility text NOT NULL DEFAULT 'restricted'
            CHECK (visibility IN ('restricted','workspace')),
        readers uuid[] NOT NULL DEFAULT '{}', deleted_at timestamptz,
        requested_id uuid, active_id uuid,
        PRIMARY KEY(tenant_id,workspace_id,id),
        FOREIGN KEY(tenant_id,workspace_id,owner_id) REFERENCES memberships
    );
    CREATE TABLE versions (
        tenant_id uuid, workspace_id uuid, document_id uuid NOT NULL, id uuid,
        number integer NOT NULL, object_key text UNIQUE NOT NULL, format text NOT NULL,
        sha256 text NOT NULL, size_bytes int NOT NULL, created_at timestamptz DEFAULT now(),
        PRIMARY KEY(tenant_id,workspace_id,document_id,id),
        UNIQUE(tenant_id,workspace_id,document_id,number),
        FOREIGN KEY(tenant_id,workspace_id,document_id) REFERENCES documents
    );
    CREATE TABLE ingestions (
        id uuid PRIMARY KEY, tenant_id uuid NOT NULL, workspace_id uuid NOT NULL,
        document_id uuid NOT NULL, version_id uuid NOT NULL, actor_id uuid NOT NULL,
        operation text NOT NULL, request_key text NOT NULL, fingerprint text NOT NULL,
        status text NOT NULL DEFAULT 'queued' CHECK(status IN ('queued','running','ready','failed')),
        attempt integer NOT NULL DEFAULT 0, error_code text, chunk_count int DEFAULT 0,
        dispatch_at timestamptz DEFAULT now(), lease_until timestamptz,
        created_at timestamptz DEFAULT now(),
        UNIQUE(tenant_id,workspace_id,document_id,id),
        UNIQUE(tenant_id,workspace_id,actor_id,operation,request_key),
        FOREIGN KEY(tenant_id,workspace_id,document_id,version_id) REFERENCES versions,
        FOREIGN KEY(tenant_id,workspace_id,actor_id) REFERENCES memberships
    );
    CREATE INDEX pending ON ingestions(dispatch_at) WHERE dispatch_at IS NOT NULL;
    ALTER TABLE documents ADD FOREIGN KEY(tenant_id,workspace_id,id,active_id)
        REFERENCES ingestions(tenant_id,workspace_id,document_id,id);
    ALTER TABLE documents ADD FOREIGN KEY(tenant_id,workspace_id,id,requested_id)
        REFERENCES ingestions(tenant_id,workspace_id,document_id,id);
    CREATE TABLE chunks (
        id uuid PRIMARY KEY DEFAULT gen_random_uuid(), tenant_id uuid NOT NULL,
        workspace_id uuid NOT NULL, document_id uuid NOT NULL, ingestion_id uuid NOT NULL,
        ordinal int NOT NULL, body text NOT NULL, locator jsonb NOT NULL,
        UNIQUE(ingestion_id,ordinal),
        FOREIGN KEY(tenant_id,workspace_id,document_id,ingestion_id) REFERENCES ingestions(tenant_id,workspace_id,document_id,id)
    );
    GRANT SELECT ON documents,versions,ingestions,chunks TO aether_app;
    GRANT INSERT ON documents,versions,ingestions TO aether_app;
    GRANT UPDATE(visibility,readers,deleted_at,requested_id) ON documents TO aether_app;
    GRANT SELECT ON documents,versions,ingestions TO aether_worker;
    GRANT UPDATE(active_id) ON documents TO aether_worker;
    GRANT UPDATE ON ingestions TO aether_worker;
    GRANT INSERT ON chunks TO aether_worker;
    CREATE POLICY visible ON documents FOR SELECT TO aether_app USING (
        deleted_at IS NULL AND workspace_role(tenant_id,workspace_id) IS NOT NULL
        AND (owner_id=actor() OR visibility='workspace' OR actor()=ANY(readers)
             OR workspace_role(tenant_id,workspace_id)='admin'));
    CREATE POLICY create_doc ON documents FOR INSERT TO aether_app WITH CHECK (
        owner_id=actor() AND workspace_role(tenant_id,workspace_id) IN ('editor','admin'));
    CREATE POLICY edit ON documents FOR UPDATE TO aether_app USING (
        workspace_role(tenant_id,workspace_id)='admin' OR
        (owner_id=actor() AND workspace_role(tenant_id,workspace_id)='editor'));
    CREATE FUNCTION valid_readers(t uuid,w uuid,ids uuid[]) RETURNS boolean LANGUAGE sql STABLE
    SECURITY DEFINER SET search_path=pg_catalog,public AS $$
        SELECT count(*)=cardinality(ids) FROM memberships
        WHERE tenant_id=t AND workspace_id=w AND user_id=ANY(ids) AND status='active'
    $$;
    CREATE FUNCTION remove_grants() RETURNS trigger LANGUAGE plpgsql
    SECURITY DEFINER SET search_path=pg_catalog,public AS $$
    BEGIN
        IF NEW.status='inactive' THEN
            UPDATE documents SET readers=array_remove(readers,NEW.user_id)
            WHERE tenant_id=NEW.tenant_id AND workspace_id=NEW.workspace_id
                AND NEW.user_id=ANY(readers);
        END IF;
        RETURN NEW;
    END $$;
    CREATE TRIGGER clear_grants AFTER UPDATE ON memberships
        FOR EACH ROW EXECUTE FUNCTION remove_grants();
    """)
    for table in ("documents", "versions", "ingestions", "chunks"):
        op.execute(f"""
            ALTER TABLE {table} ENABLE ROW LEVEL SECURITY;
            ALTER TABLE {table} FORCE ROW LEVEL SECURITY;
            CREATE POLICY processing ON {table} TO aether_worker USING(true) WITH CHECK(true);
        """)
        if table != "documents":
            op.execute(f"""
                CREATE POLICY readable ON {table} FOR SELECT TO aether_app USING (
                    EXISTS(SELECT FROM documents d WHERE (d.tenant_id,d.workspace_id,d.id)=
                    ({table}.tenant_id,{table}.workspace_id,{table}.document_id)));
            """)
        if table in ("versions", "ingestions"):
            op.execute(f"""
                CREATE POLICY submit ON {table} FOR INSERT TO aether_app WITH CHECK (
                    EXISTS(SELECT FROM documents d WHERE (d.tenant_id,d.workspace_id,d.id)=
                    ({table}.tenant_id,{table}.workspace_id,{table}.document_id) AND
                    (workspace_role(d.tenant_id,d.workspace_id)='admin' OR
                    (d.owner_id=actor() AND workspace_role(d.tenant_id,d.workspace_id)='editor'))));
            """)


def downgrade():
    op.execute("""
        DROP TRIGGER clear_grants ON memberships;
        DROP FUNCTION remove_grants(), valid_readers(uuid,uuid,uuid[]);
        DROP TABLE chunks,ingestions,versions,documents;
    """)
