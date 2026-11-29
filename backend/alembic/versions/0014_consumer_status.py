"""Persist the scheduled consumer's last successful batches."""
from alembic import op

revision = "0014_consumer_status"
down_revision = "0013_private_erasure"
branch_labels = None
depends_on = None


def upgrade():
    op.execute("""
        CREATE TABLE app.consumer_status (
            singleton boolean PRIMARY KEY DEFAULT true CHECK (singleton),
            last_success_at timestamptz NOT NULL,
            processed_jobs integer NOT NULL CHECK (processed_jobs >= 0)
        );
        REVOKE ALL ON app.consumer_status FROM PUBLIC;
        GRANT SELECT ON app.consumer_status TO app_user;
        GRANT SELECT, INSERT, UPDATE ON app.consumer_status TO ingestion_worker_role;
    """)


def downgrade():
    op.execute("DROP TABLE app.consumer_status")
