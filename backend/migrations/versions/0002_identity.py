"""Single-issuer identities and isolated tenant/workspace memberships."""
from alembic import op

revision = "0002"
down_revision = "0001"

TABLES = ("users", "tenants", "tenant_members", "workspaces", "memberships")


def upgrade():
    op.execute("""
    CREATE TABLE users (id uuid PRIMARY KEY);
    CREATE TABLE tenants (id uuid PRIMARY KEY, name text NOT NULL);
    CREATE TABLE tenant_members (
        tenant_id uuid REFERENCES tenants, user_id uuid REFERENCES users,
        role text NOT NULL CHECK (role IN ('admin','member')),
        PRIMARY KEY (tenant_id,user_id)
    );
    CREATE INDEX tenant_users ON tenant_members(user_id);
    CREATE TABLE workspaces (
        tenant_id uuid REFERENCES tenants, id uuid, name text NOT NULL,
        PRIMARY KEY (tenant_id,id), UNIQUE (tenant_id,name)
    );
    CREATE TABLE memberships (
        tenant_id uuid, workspace_id uuid, user_id uuid,
        role text NOT NULL CHECK (role IN ('admin','editor','reader')),
        status text NOT NULL CHECK (status IN ('active','inactive')),
        PRIMARY KEY (tenant_id,workspace_id,user_id),
        FOREIGN KEY (tenant_id,workspace_id) REFERENCES workspaces,
        FOREIGN KEY (tenant_id,user_id) REFERENCES tenant_members
    );
    CREATE INDEX workspace_users ON memberships(user_id,tenant_id);
    CREATE FUNCTION actor() RETURNS uuid LANGUAGE sql STABLE AS $$
        SELECT nullif(current_setting('app.actor',true),'')::uuid
    $$;

    -- Fixed search paths and actor-only lookups avoid recursive membership policies.
    CREATE FUNCTION tenant_role(t uuid) RETURNS text LANGUAGE sql STABLE
    SECURITY DEFINER SET search_path = pg_catalog, public AS $$
        SELECT role FROM tenant_members WHERE tenant_id=t AND user_id=actor()
    $$;
    CREATE FUNCTION workspace_role(t uuid,w uuid) RETURNS text LANGUAGE sql STABLE
    SECURITY DEFINER SET search_path = pg_catalog, public AS $$
        SELECT role FROM memberships WHERE tenant_id=t AND workspace_id=w
        AND user_id=actor() AND status='active'
    $$;
    CREATE FUNCTION grant_creator() RETURNS trigger LANGUAGE plpgsql
    SECURITY DEFINER SET search_path = pg_catalog, public AS $$
    BEGIN
        IF TG_TABLE_NAME='tenants' THEN
            INSERT INTO tenant_members VALUES (NEW.id,actor(),'admin');
        ELSE
            INSERT INTO memberships VALUES (NEW.tenant_id,NEW.id,actor(),'admin','active');
        END IF;
        RETURN NEW;
    END $$;
    CREATE TRIGGER tenant_creator AFTER INSERT ON tenants
        FOR EACH ROW EXECUTE FUNCTION grant_creator();
    CREATE TRIGGER workspace_creator AFTER INSERT ON workspaces
        FOR EACH ROW EXECUTE FUNCTION grant_creator();
    """)
    for table in TABLES:
        op.execute(f"ALTER TABLE {table} ENABLE ROW LEVEL SECURITY")
        op.execute(f"ALTER TABLE {table} FORCE ROW LEVEL SECURITY")
        op.execute(f"GRANT SELECT, INSERT ON {table} TO aether_app")
    op.execute("""
    GRANT UPDATE(role,status) ON memberships TO aether_app;
    CREATE POLICY self ON users USING (id=actor());
    CREATE POLICY visible ON tenants FOR SELECT USING (tenant_role(id) IS NOT NULL);
    CREATE POLICY creation ON tenants FOR INSERT WITH CHECK (actor() IS NOT NULL);
    CREATE POLICY visible ON tenant_members FOR SELECT
        USING (user_id=actor() OR tenant_role(tenant_id)='admin');
    CREATE POLICY addition ON tenant_members FOR INSERT WITH CHECK (tenant_role(tenant_id)='admin');
    CREATE POLICY visible ON workspaces FOR SELECT USING (workspace_role(tenant_id,id) IS NOT NULL);
    CREATE POLICY creation ON workspaces FOR INSERT WITH CHECK (tenant_role(tenant_id)='admin');
    CREATE POLICY visible ON memberships FOR SELECT USING (
        user_id=actor() OR workspace_role(tenant_id,workspace_id)='admin'
    );
    CREATE POLICY manage ON memberships FOR ALL
        USING (workspace_role(tenant_id,workspace_id)='admin')
        WITH CHECK (workspace_role(tenant_id,workspace_id)='admin');
    """)


def downgrade():
    for table in reversed(TABLES):
        op.execute(f"DROP TABLE {table} CASCADE")
    op.execute("""
        DROP FUNCTION grant_creator(), workspace_role(uuid,uuid), tenant_role(uuid), actor();
    """)
