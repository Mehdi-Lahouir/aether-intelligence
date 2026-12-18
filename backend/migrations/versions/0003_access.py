"""Workspace credentials, membership history and request accounting."""
from alembic import op

revision = "0003"
down_revision = "0002"


def upgrade():
    op.execute("""
    CREATE TABLE api_keys (
        id uuid PRIMARY KEY, tenant_id uuid NOT NULL, workspace_id uuid NOT NULL,
        issuer_id uuid NOT NULL, digest bytea UNIQUE NOT NULL, scopes text[] NOT NULL,
        created_at timestamptz NOT NULL DEFAULT now(), expires_at timestamptz NOT NULL,
        revoked_at timestamptz,
        FOREIGN KEY (tenant_id,workspace_id,issuer_id)
            REFERENCES memberships(tenant_id,workspace_id,user_id),
        CHECK (expires_at>created_at AND cardinality(scopes)>0 AND
               scopes <@ ARRAY['workspace:read','usage:read','audit:read'])
    );
    CREATE INDEX workspace_keys ON api_keys(tenant_id,workspace_id,issuer_id);
    ALTER TABLE api_keys ENABLE ROW LEVEL SECURITY;
    ALTER TABLE api_keys FORCE ROW LEVEL SECURITY;
    GRANT SELECT, INSERT, UPDATE(revoked_at) ON api_keys TO aether_app;
    CREATE POLICY visible ON api_keys FOR SELECT USING (
        workspace_role(tenant_id,workspace_id)='admin' OR
        (issuer_id=actor() AND workspace_role(tenant_id,workspace_id) IS NOT NULL));
    CREATE POLICY issue ON api_keys FOR INSERT WITH CHECK (
        issuer_id=actor() AND workspace_role(tenant_id,workspace_id) IS NOT NULL);
    CREATE POLICY revoke ON api_keys FOR UPDATE USING (
        revoked_at IS NULL AND (issuer_id=actor() OR workspace_role(tenant_id,workspace_id)='admin')
    ) WITH CHECK (revoked_at IS NOT NULL);

    CREATE FUNCTION resolve_key(t uuid,w uuid,d bytea)
    RETURNS TABLE(issuer uuid,key_id uuid,permissions text[])
    LANGUAGE sql STABLE SECURITY DEFINER SET search_path=pg_catalog,public AS $$
        SELECT k.issuer_id,k.id,k.scopes FROM api_keys k JOIN memberships m
          ON (k.tenant_id,k.workspace_id,k.issuer_id)=(m.tenant_id,m.workspace_id,m.user_id)
        WHERE k.tenant_id=t AND k.workspace_id=w AND k.digest=d
          AND k.revoked_at IS NULL AND k.expires_at>now() AND m.status='active'
    $$;
    REVOKE ALL ON FUNCTION resolve_key(uuid,uuid,bytea) FROM PUBLIC;
    GRANT EXECUTE ON FUNCTION resolve_key(uuid,uuid,bytea) TO aether_app;

    CREATE TABLE audit_events (
        id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
        tenant_id uuid NOT NULL REFERENCES tenants, workspace_id uuid,
        actor_id uuid NOT NULL REFERENCES users, action text NOT NULL,
        target_id uuid NOT NULL, role text, status text,
        occurred_at timestamptz NOT NULL DEFAULT clock_timestamp(),
        FOREIGN KEY (tenant_id,workspace_id) REFERENCES workspaces
    );
    CREATE FUNCTION audit_change() RETURNS trigger LANGUAGE plpgsql
    SECURITY DEFINER SET search_path=pg_catalog,public AS $$
    BEGIN
        IF TG_TABLE_NAME='api_keys' THEN
            INSERT INTO audit_events(tenant_id,workspace_id,actor_id,action,target_id)
            VALUES(NEW.tenant_id,NEW.workspace_id,actor(),
                CASE WHEN TG_OP='INSERT' THEN 'key.created' ELSE 'key.revoked' END,NEW.id);
        ELSIF TG_TABLE_NAME='memberships' THEN
            INSERT INTO audit_events(tenant_id,workspace_id,actor_id,action,target_id,role,status)
            VALUES(NEW.tenant_id,NEW.workspace_id,actor(),'workspace.member',NEW.user_id,NEW.role,NEW.status);
            IF NEW.status='inactive' THEN
                UPDATE api_keys SET revoked_at=now() WHERE tenant_id=NEW.tenant_id
                  AND workspace_id=NEW.workspace_id AND issuer_id=NEW.user_id AND revoked_at IS NULL;
            END IF;
        ELSE
            INSERT INTO audit_events(tenant_id,actor_id,action,target_id,role)
            VALUES(NEW.tenant_id,actor(),'tenant.member',NEW.user_id,NEW.role);
        END IF;
        RETURN NEW;
    END $$;
    CREATE TRIGGER key_event AFTER INSERT OR UPDATE ON api_keys
        FOR EACH ROW EXECUTE FUNCTION audit_change();
    CREATE TRIGGER membership_event AFTER INSERT OR UPDATE ON memberships
        FOR EACH ROW EXECUTE FUNCTION audit_change();
    CREATE TRIGGER tenant_member_event AFTER INSERT OR UPDATE ON tenant_members
        FOR EACH ROW EXECUTE FUNCTION audit_change();

    CREATE TABLE usage_events (
        id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
        tenant_id uuid NOT NULL, workspace_id uuid NOT NULL,
        actor_id uuid NOT NULL REFERENCES users, key_id uuid REFERENCES api_keys,
        operation text NOT NULL, latency_ms integer NOT NULL,
        occurred_at timestamptz NOT NULL DEFAULT clock_timestamp(),
        FOREIGN KEY (tenant_id,workspace_id) REFERENCES workspaces
    );
    GRANT INSERT ON usage_events TO aether_app;
    CREATE POLICY record ON usage_events FOR INSERT WITH CHECK (
        actor_id=actor() AND tenant_role(tenant_id) IS NOT NULL);
    """)
    for table in ("audit_events", "usage_events"):
        op.execute(f"""
            ALTER TABLE {table} ENABLE ROW LEVEL SECURITY;
            ALTER TABLE {table} FORCE ROW LEVEL SECURITY;
            GRANT SELECT ON {table} TO aether_app;
            CREATE INDEX {table}_page ON {table}(tenant_id,workspace_id,id DESC);
            CREATE POLICY inspect ON {table} FOR SELECT USING (
                workspace_role(tenant_id,workspace_id)='admin' OR
                (workspace_id IS NULL AND tenant_role(tenant_id)='admin'));
        """)


def downgrade():
    op.execute("""
        DROP TRIGGER membership_event ON memberships;
        DROP TRIGGER tenant_member_event ON tenant_members;
        DROP TABLE usage_events, audit_events, api_keys;
        DROP FUNCTION audit_change(), resolve_key(uuid,uuid,bytea);
    """)
