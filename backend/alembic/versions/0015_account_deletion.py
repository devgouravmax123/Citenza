"""Retry Firebase identity deletion after committing account erasure."""
from alembic import op

revision = "0015_account_deletion"
down_revision = "0014_consumer_status"
branch_labels = None
depends_on = None


def upgrade():
    op.execute("""
        CREATE TABLE public.firebase_account_deletions (
            firebase_uid varchar(128) PRIMARY KEY,
            next_attempt_at timestamptz NOT NULL DEFAULT now()
        );
        REVOKE ALL ON public.firebase_account_deletions FROM PUBLIC;
        GRANT SELECT, INSERT, UPDATE, DELETE ON public.firebase_account_deletions TO app_user;
    """)


def downgrade():
    op.execute("""
        LOCK TABLE public.firebase_account_deletions IN ACCESS EXCLUSIVE MODE;
        DO $$ BEGIN
            IF EXISTS (SELECT FROM public.firebase_account_deletions) THEN
                RAISE EXCEPTION 'Complete queued Firebase account deletions before downgrading';
            END IF;
        END $$;
        DROP TABLE public.firebase_account_deletions;
    """)
