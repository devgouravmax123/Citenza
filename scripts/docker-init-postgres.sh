#!/bin/sh
set -eu

psql --username "$POSTGRES_USER" --dbname "$POSTGRES_DB" --file /opt/citenza/bootstrap_roles.sql
psql --username "$POSTGRES_USER" --dbname "$POSTGRES_DB" --set ON_ERROR_STOP=1 <<'SQL'
\getenv api_password CITENZA_DB_API_PASSWORD
\getenv worker_password CITENZA_DB_WORKER_PASSWORD
ALTER ROLE sebi_api PASSWORD :'api_password';
ALTER ROLE sebi_worker PASSWORD :'worker_password';
SQL
