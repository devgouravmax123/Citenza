"""Record private erasures in the same transaction as parent deletion."""
from alembic import op

revision = "0013_private_erasure"
down_revision = "0012_generalize_document_model"
branch_labels = None
depends_on = None


def upgrade():
    op.execute("""
        CREATE TABLE app.upload_reservation (
            document_id text PRIMARY KEY, collection_id text NOT NULL, workspace_id uuid NOT NULL,
            next_attempt timestamptz NOT NULL DEFAULT now()+interval '1 hour'
        );
        GRANT SELECT, INSERT, DELETE, UPDATE(next_attempt) ON app.upload_reservation TO app_user;
        GRANT SELECT, DELETE, UPDATE(next_attempt) ON app.upload_reservation TO ingestion_worker_role;
        CREATE TABLE app.private_erasure (
            workspace_id uuid NOT NULL,
            collection_id text NOT NULL,
            document_id text NOT NULL,
            state text NOT NULL DEFAULT 'pending' CHECK (state IN ('pending','processing','retry','complete')),
            sources text[] NOT NULL DEFAULT ARRAY[]::text[],
            attempts integer NOT NULL DEFAULT 0,
            next_attempt timestamptz NOT NULL DEFAULT now(),
            created_at timestamptz NOT NULL DEFAULT now(),
            last_error text,
            completed_at timestamptz,
            PRIMARY KEY (collection_id, document_id)
        );
        GRANT SELECT ON app.private_erasure TO app_user, ingestion_worker_role;
        GRANT UPDATE (state,attempts,next_attempt,last_error,completed_at) ON app.private_erasure TO ingestion_worker_role;
        GRANT USAGE ON SCHEMA app TO worker_proc_owner;
        GRANT INSERT ON app.private_erasure TO worker_proc_owner;
        GRANT SELECT (id,workspace_id,is_system,is_public) ON public.collections TO worker_proc_owner;
        CREATE FUNCTION app.record_private_erasure() RETURNS trigger
        LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
        DECLARE cid text; did text; refs text[];
        BEGIN
          IF TG_TABLE_NAME = 'collections' THEN
            IF OLD.is_system OR OLD.is_public THEN
              RAISE EXCEPTION 'protected collection';
            END IF;
            cid := OLD.id; did := '';
          ELSE
            cid := OLD.collection_id; did := OLD.id;
          END IF;
          IF EXISTS (SELECT FROM public.collections c WHERE c.id=cid AND c.workspace_id=OLD.workspace_id
                     AND (c.is_public OR c.is_system)) THEN RAISE EXCEPTION 'protected collection'; END IF;
          SELECT array_agg(DISTINCT j.source_url) INTO refs FROM public.ingestion_jobs j
            WHERE j.workspace_id=OLD.workspace_id AND j.collection_id=cid AND (did='' OR j.document_id=did)
              AND (j.source_url LIKE 'upload://%' OR j.source_url LIKE 's3://%');
          INSERT INTO app.private_erasure(workspace_id,collection_id,document_id,sources)
            VALUES(OLD.workspace_id,cid,did,COALESCE(refs,ARRAY[]::text[])) ON CONFLICT DO NOTHING;
          DELETE FROM public.ingestion_jobs WHERE workspace_id=OLD.workspace_id
            AND collection_id=cid AND (did='' OR document_id=did);
          RETURN OLD;
        END $$;
        ALTER FUNCTION app.record_private_erasure() OWNER TO worker_proc_owner;
        REVOKE ALL ON FUNCTION app.record_private_erasure() FROM PUBLIC;
        CREATE FUNCTION app.reject_revoked_identity() RETURNS trigger
        LANGUAGE plpgsql SET search_path=pg_catalog,pg_temp AS $$
        DECLARE cid text; did text;
        BEGIN
          IF TG_TABLE_NAME='collections' THEN cid:=NEW.id; did:='';
          ELSE cid:=NEW.collection_id; did:=NEW.id; END IF;
          IF EXISTS(SELECT FROM app.private_erasure e WHERE e.collection_id=cid AND e.document_id IN ('',did)) THEN
            RAISE EXCEPTION 'Revoked resource identity';
          END IF;
          RETURN NEW;
        END $$;
        GRANT SELECT ON app.private_erasure TO worker_proc_owner;
        CREATE TRIGGER reject_revoked_document BEFORE INSERT ON public.regulatory_documents
          FOR EACH ROW EXECUTE FUNCTION app.reject_revoked_identity();
        CREATE TRIGGER reject_revoked_collection BEFORE INSERT ON public.collections
          FOR EACH ROW EXECUTE FUNCTION app.reject_revoked_identity();
        CREATE TRIGGER record_document_erasure BEFORE DELETE ON public.regulatory_documents
          FOR EACH ROW EXECUTE FUNCTION app.record_private_erasure();
        CREATE TRIGGER record_collection_erasure BEFORE DELETE ON public.collections
          FOR EACH ROW EXECUTE FUNCTION app.record_private_erasure();
    """)


def downgrade():
    op.execute("""
        DO $$ BEGIN
          IF EXISTS (SELECT FROM app.private_erasure) OR EXISTS (SELECT FROM app.upload_reservation) THEN
            RAISE EXCEPTION 'Cannot discard durable privacy tombstones';
          END IF;
        END $$;
        DROP TRIGGER record_collection_erasure ON public.collections;
        DROP TRIGGER record_document_erasure ON public.regulatory_documents;
        DROP TRIGGER reject_revoked_collection ON public.collections;
        DROP TRIGGER reject_revoked_document ON public.regulatory_documents;
        DROP FUNCTION app.reject_revoked_identity();
        DROP FUNCTION app.record_private_erasure();
        DROP TABLE app.private_erasure;
        DROP TABLE app.upload_reservation;
        REVOKE SELECT (id,workspace_id,is_system,is_public) ON public.collections FROM worker_proc_owner;
    """)
