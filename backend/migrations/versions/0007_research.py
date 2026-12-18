"""Durable private research graph checkpoints."""
from alembic import op

revision = "0007"
down_revision = "0006"


def upgrade():
    op.execute("""
        CREATE TABLE research_runs (
            id uuid PRIMARY KEY, tenant_id uuid NOT NULL, workspace_id uuid NOT NULL,
            thread_id uuid NOT NULL, owner_id uuid NOT NULL, request_key text NOT NULL,
            task text NOT NULL, document_ids uuid[] NOT NULL,
            status text NOT NULL DEFAULT 'queued'
                CHECK(status IN ('queued','running','ready','failed')),
            checkpoint jsonb NOT NULL DEFAULT '{"stage":"planner"}',
            steps int NOT NULL DEFAULT 0, error_code text, result_message_id uuid,
            created_at timestamptz NOT NULL DEFAULT now(),
            deadline timestamptz NOT NULL DEFAULT now()+interval '3 minutes',
            UNIQUE(tenant_id,workspace_id,thread_id,owner_id,request_key),
            FOREIGN KEY(tenant_id,workspace_id,thread_id) REFERENCES threads,
            FOREIGN KEY(tenant_id,workspace_id,owner_id) REFERENCES memberships,
            FOREIGN KEY(tenant_id,workspace_id,thread_id,result_message_id) REFERENCES messages,
            CHECK ((status='ready')=(result_message_id IS NOT NULL))
        );
        CREATE INDEX research_pending ON research_runs(created_at)
            WHERE status IN ('queued','running');
        ALTER TABLE research_runs ENABLE ROW LEVEL SECURITY;
        ALTER TABLE research_runs FORCE ROW LEVEL SECURITY;
        CREATE POLICY private_run ON research_runs TO aether_app USING (
            owner_id=actor() AND EXISTS(SELECT FROM threads t
                WHERE (t.tenant_id,t.workspace_id,t.id)=
                (research_runs.tenant_id,research_runs.workspace_id,research_runs.thread_id))
        );
        GRANT SELECT, INSERT, UPDATE(status,checkpoint,steps,error_code,result_message_id)
            ON research_runs TO aether_app;

        -- Lock only one pending job. Its documents are read later under the owner's RLS.
        CREATE FUNCTION next_research() RETURNS TABLE(run_id uuid, principal uuid)
        LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog,public AS $$
        DECLARE job research_runs;
        BEGIN
            SELECT * INTO job FROM research_runs WHERE status IN ('queued','running')
                ORDER BY created_at,id FOR UPDATE SKIP LOCKED LIMIT 1;
            IF NOT FOUND THEN RETURN; END IF;
            IF job.deadline <= clock_timestamp() OR NOT EXISTS (
                SELECT FROM memberships WHERE (tenant_id,workspace_id,user_id)=
                (job.tenant_id,job.workspace_id,job.owner_id) AND status='active'
            ) THEN
                UPDATE research_runs SET status='failed',
                    error_code=CASE WHEN job.deadline<=clock_timestamp()
                        THEN 'deadline' ELSE 'access_changed' END WHERE id=job.id;
                RETURN;
            END IF;
            RETURN QUERY SELECT job.id,job.owner_id;
        END $$;
        REVOKE ALL ON FUNCTION next_research() FROM PUBLIC;
        GRANT EXECUTE ON FUNCTION next_research() TO aether_app;
    """)


def downgrade():
    op.execute("DROP FUNCTION next_research(); DROP TABLE research_runs;")
