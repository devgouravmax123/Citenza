-- =============================================================================
-- SEBI RAG Assistant - Neon PostgreSQL Security & Role Bootstrap Script
-- =============================================================================
-- Target Environment: Neon Serverless PostgreSQL (PostgreSQL 16)
-- Execution Role: neondb_owner (Project Owner / Tenant Admin)
-- Connection Endpoint: DIRECT connection (port 5432, unpooled)
--
-- Purpose:
--   Pre-provisions the least-privilege role hierarchy, schema boundaries,
--   and directional memberships required by Alembic migrations (0001 through 0007)
--   WITHOUT requiring PostgreSQL superuser privileges.
--
-- Safety Guarantees:
--   1. Atomic: Steps 1-6 are wrapped in an explicit transaction block (BEGIN...COMMIT).
--   2. Idempotent: Can be safely re-run without dropping or corrupting data.
--   3. Fail-Closed: Validates role attributes and aborts on privilege anomalies.
--   4. Zero Secrets: Passwords must be supplied via psql variables or prompt.
-- =============================================================================

\set ON_ERROR_STOP on

BEGIN;

-- -----------------------------------------------------------------------------
-- Step 1: Pre-Create Application Schema & Assert Expected Ownership
-- -----------------------------------------------------------------------------
CREATE SCHEMA IF NOT EXISTS app;

DO $$
DECLARE
    v_schema_owner TEXT;
BEGIN
    SELECT pg_get_userbyid(nspowner)
    INTO v_schema_owner
    FROM pg_namespace
    WHERE nspname = 'app';

    IF v_schema_owner IS DISTINCT FROM CURRENT_USER AND v_schema_owner IS DISTINCT FROM SESSION_USER THEN
        RAISE EXCEPTION 'SECURITY VIOLATION: Schema "app" exists but is owned by "%", expected "%". Aborting to prevent privilege confusion.',
            v_schema_owner, CURRENT_USER
            USING ERRCODE = '42501';
    END IF;
END
$$;

-- -----------------------------------------------------------------------------
-- Step 2: Provision NOLOGIN System and Security Group Roles
-- -----------------------------------------------------------------------------
DO $$
BEGIN
    -- Procedural Owner: Owns SECURITY DEFINER functions in schema app
    IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'worker_proc_owner') THEN
        CREATE ROLE worker_proc_owner WITH NOLOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE NOBYPASSRLS;
        RAISE NOTICE 'Created role: worker_proc_owner';
    END IF;

    -- Authentication Procedure Owner (Dormant placeholder for auth routines)
    IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'auth_proc_owner') THEN
        CREATE ROLE auth_proc_owner WITH NOLOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE NOBYPASSRLS;
        RAISE NOTICE 'Created role: auth_proc_owner';
    END IF;

    -- Ingestion Worker Group: Assigned to background worker logins
    IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'ingestion_worker_role') THEN
        CREATE ROLE ingestion_worker_role WITH NOLOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE NOBYPASSRLS;
        RAISE NOTICE 'Created role: ingestion_worker_role';
    END IF;

    -- Web Application Group: Assigned to web backend login
    IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'app_user') THEN
        CREATE ROLE app_user WITH NOLOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE NOBYPASSRLS;
        RAISE NOTICE 'Created role: app_user';
    END IF;
END
$$;

-- -----------------------------------------------------------------------------
-- Step 3: Assert Least-Privilege Invariants (Fail-Closed Guard for Group Roles)
-- -----------------------------------------------------------------------------
DO $$
DECLARE
    v_invalid_count INT;
BEGIN
    SELECT count(*)
    INTO v_invalid_count
    FROM pg_roles
    WHERE rolname IN ('worker_proc_owner', 'auth_proc_owner', 'ingestion_worker_role', 'app_user')
      AND (rolcanlogin OR rolsuper OR rolcreaterole OR rolcreatedb OR rolbypassrls);

    IF v_invalid_count > 0 THEN
        RAISE EXCEPTION 'SECURITY VIOLATION: One or more system roles violate least-privilege invariants (found login, superuser, or elevated flags).'
            USING ERRCODE = '28000';
    END IF;
END
$$;

-- -----------------------------------------------------------------------------
-- Step 4: Schema Privileges for Function Ownership Transfer
-- -----------------------------------------------------------------------------
-- In PostgreSQL 16, ALTER FUNCTION ... OWNER TO <role> requires that the target
-- role holds CREATE privilege on the function's schema.
GRANT USAGE, CREATE ON SCHEMA app TO worker_proc_owner;
GRANT USAGE ON SCHEMA app TO ingestion_worker_role, app_user;

-- -----------------------------------------------------------------------------
-- Step 5: Establish Directional Membership for Migration Executor
-- -----------------------------------------------------------------------------
-- 1. worker_proc_owner -> neondb_owner:
--    - SET TRUE: Required by PostgreSQL 16 to execute ALTER FUNCTION ... OWNER TO worker_proc_owner.
--    - INHERIT TRUE: Required so neondb_owner inherits owner privileges to execute subsequent
--      REVOKE and GRANT statements in migrations 0004 & 0005 without issuing SET ROLE.
--    - In PostgreSQL 16+, the creating role automatically receives ADMIN TRUE. Granting
--      SET TRUE, INHERIT TRUE authorizes ownership transfer and routine maintenance.
--
-- 2. ingestion_worker_role -> neondb_owner:
--    - In PostgreSQL 16+, creating ingestion_worker_role automatically establishes membership
--      with ADMIN TRUE, INHERIT FALSE, SET FALSE. Re-granting ADMIN explicitly is redundant
--      and rejected by PostgreSQL grantor cycle validation.
DO $$
BEGIN
    EXECUTE format('GRANT worker_proc_owner TO %I WITH SET TRUE, INHERIT TRUE', CURRENT_USER);
    RAISE NOTICE 'Configured directional memberships on worker_proc_owner for %', CURRENT_USER;
END
$$;

-- -----------------------------------------------------------------------------
-- Step 6: Provision & Validate Dedicated Operational Worker Login Role (sebi_worker)
-- -----------------------------------------------------------------------------
-- sebi_worker is an operational login role strictly isolated from web API credentials.
-- If absent, it is created with LOGIN enabled but NO initial password (password unset).
-- The operator must set a secure password separately via ALTER ROLE or environment script.
DO $$
DECLARE
    v_worker_role_exists BOOLEAN;
    v_invalid_attr_count INT;
    v_forbidden_edge_count INT;
BEGIN
    SELECT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'sebi_worker') INTO v_worker_role_exists;

    IF NOT v_worker_role_exists THEN
        -- Create login role without password; operator sets password securely in runbook Step 4
        CREATE ROLE sebi_worker WITH LOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE NOBYPASSRLS CONNECTION LIMIT 10;
        RAISE NOTICE 'Provisioned login role "sebi_worker" (password unset; must be set via secure ALTER ROLE).';
    END IF;

    -- Assert role attribute invariants (fail closed if elevated flags exist)
    SELECT count(*)
    INTO v_invalid_attr_count
    FROM pg_roles
    WHERE rolname = 'sebi_worker'
      AND (rolsuper OR rolcreaterole OR rolcreatedb OR rolbypassrls);

    IF v_invalid_attr_count > 0 THEN
        RAISE EXCEPTION 'SECURITY VIOLATION: Role "sebi_worker" possesses elevated attributes (superuser, createrole, createdb, or bypassrls).'
            USING ERRCODE = '28000';
    END IF;

    -- Configure safe worker membership:
    --   - INHERIT TRUE: Worker automatically inherits USAGE and EXECUTE grants.
    --   - SET FALSE: Worker cannot issue SET ROLE to switch identities.
    --   - ADMIN FALSE: Worker cannot grant or delegate ingestion_worker_role to other roles.
    GRANT ingestion_worker_role TO sebi_worker WITH INHERIT TRUE, SET FALSE, ADMIN FALSE;

    -- Explicit database CONNECT: guarantees connectivity even if PUBLIC CONNECT is tightened
    EXECUTE format('GRANT CONNECT ON DATABASE %I TO sebi_worker', current_database());
    RAISE NOTICE 'Configured operational role "sebi_worker" with ingestion_worker_role and database CONNECT.';

    -- Assert no forbidden direct or transitive memberships (cannot inherit or assume worker_proc_owner, auth_proc_owner, app_user, sebi_api, neondb_owner, or executor)
    WITH RECURSIVE worker_membership_tree(roleid) AS (
        -- Base case: direct memberships granted to sebi_worker
        SELECT m.roleid
        FROM pg_auth_members m
        JOIN pg_roles r ON m.member = r.oid
        WHERE r.rolname = 'sebi_worker'
        UNION
        -- Recursive case: group memberships granted to roles in the tree (traversing member -> roleid)
        SELECT m.roleid
        FROM pg_auth_members m
        JOIN worker_membership_tree tree ON m.member = tree.roleid
    )
    SELECT count(*)
    INTO v_forbidden_edge_count
    FROM worker_membership_tree tree
    JOIN pg_roles group_r ON tree.roleid = group_r.oid
    WHERE group_r.rolname IN (
        'worker_proc_owner',
        'auth_proc_owner',
        'app_user',
        'sebi_api',
        'neondb_owner',
        CURRENT_USER
    );

    IF v_forbidden_edge_count > 0 THEN
        RAISE EXCEPTION 'SECURITY VIOLATION: Role "sebi_worker" possesses unauthorized direct or transitive membership in privileged or application roles.'
            USING ERRCODE = '28000';
    END IF;
END
$$;

-- -----------------------------------------------------------------------------
-- Step 6b: Provision & Validate Dedicated Operational Web API Login Role (sebi_api)
-- -----------------------------------------------------------------------------
-- sebi_api is an operational login role strictly isolated from worker and admin credentials.
-- If absent, it is created with LOGIN enabled but NO initial password (password unset).
-- The operator must set a secure password separately via ALTER ROLE or environment script.
DO $$
DECLARE
    v_api_role_exists BOOLEAN;
    v_invalid_attr_count INT;
    v_forbidden_edge_count INT;
BEGIN
    SELECT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'sebi_api') INTO v_api_role_exists;

    IF NOT v_api_role_exists THEN
        -- Create login role without password; operator sets password securely
        CREATE ROLE sebi_api WITH LOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE NOBYPASSRLS CONNECTION LIMIT 50;
        RAISE NOTICE 'Provisioned login role "sebi_api" (password unset; must be set via secure ALTER ROLE).';
    END IF;

    -- Assert role attribute invariants (fail closed if elevated flags exist)
    SELECT count(*)
    INTO v_invalid_attr_count
    FROM pg_roles
    WHERE rolname = 'sebi_api'
      AND (rolsuper OR rolcreaterole OR rolcreatedb OR rolbypassrls);

    IF v_invalid_attr_count > 0 THEN
        RAISE EXCEPTION 'SECURITY VIOLATION: Role "sebi_api" possesses elevated attributes (superuser, createrole, createdb, or bypassrls).'
            USING ERRCODE = '28000';
    END IF;

    -- Configure safe API membership:
    --   - INHERIT TRUE: API automatically inherits app_user table and schema grants.
    --   - SET FALSE: API cannot issue SET ROLE to switch identities.
    --   - ADMIN FALSE: API cannot grant or delegate app_user to other roles.
    GRANT app_user TO sebi_api WITH INHERIT TRUE, SET FALSE, ADMIN FALSE;

    -- Explicit database CONNECT: guarantees connectivity even if PUBLIC CONNECT is tightened
    EXECUTE format('GRANT CONNECT ON DATABASE %I TO sebi_api', current_database());
    RAISE NOTICE 'Configured operational role "sebi_api" with app_user and database CONNECT.';

    -- Assert no forbidden direct or transitive memberships (cannot inherit or assume worker_proc_owner, auth_proc_owner, ingestion_worker_role, sebi_worker, neondb_owner, or executor)
    WITH RECURSIVE api_membership_tree(roleid) AS (
        -- Base case: direct memberships granted to sebi_api
        SELECT m.roleid
        FROM pg_auth_members m
        JOIN pg_roles r ON m.member = r.oid
        WHERE r.rolname = 'sebi_api'
        UNION
        -- Recursive case: group memberships granted to roles in the tree (traversing member -> roleid)
        SELECT m.roleid
        FROM pg_auth_members m
        JOIN api_membership_tree tree ON m.member = tree.roleid
    )
    SELECT count(*)
    INTO v_forbidden_edge_count
    FROM api_membership_tree tree
    JOIN pg_roles group_r ON tree.roleid = group_r.oid
    WHERE group_r.rolname IN (
        'worker_proc_owner',
        'auth_proc_owner',
        'ingestion_worker_role',
        'sebi_worker',
        'neondb_owner',
        CURRENT_USER
    );

    IF v_forbidden_edge_count > 0 THEN
        RAISE EXCEPTION 'SECURITY VIOLATION: Role "sebi_api" possesses unauthorized direct or transitive membership in privileged or worker roles.'
            USING ERRCODE = '28000';
    END IF;
END
$$;

COMMIT;

-- =============================================================================
-- Step 7: Verification Catalog Queries
-- =============================================================================
-- 1. Role Attributes & Capabilities
SELECT
    r.rolname,
    r.rolcanlogin,
    r.rolsuper,
    r.rolcreaterole,
    r.rolcreatedb,
    r.rolbypassrls,
    r.rolconnlimit
FROM pg_roles r
WHERE r.rolname IN ('worker_proc_owner', 'auth_proc_owner', 'ingestion_worker_role', 'app_user', 'sebi_worker', 'sebi_api')
ORDER BY r.rolname;

-- 2. Directional Membership Edges & Options (PostgreSQL 16)
SELECT
    member_r.rolname AS member_principal,
    group_r.rolname AS granted_group_role,
    grantor_r.rolname AS grantor_principal,
    m.admin_option,
    m.inherit_option,
    m.set_option
FROM pg_auth_members m
JOIN pg_roles member_r ON m.member = member_r.oid
JOIN pg_roles group_r ON m.roleid = group_r.oid
JOIN pg_roles grantor_r ON m.grantor = grantor_r.oid
WHERE member_r.rolname IN ('worker_proc_owner', 'auth_proc_owner', 'ingestion_worker_role', 'app_user', 'sebi_worker', 'sebi_api', CURRENT_USER)
   OR group_r.rolname IN ('worker_proc_owner', 'auth_proc_owner', 'ingestion_worker_role', 'app_user', 'sebi_worker', 'sebi_api')
ORDER BY member_r.rolname, group_r.rolname;
