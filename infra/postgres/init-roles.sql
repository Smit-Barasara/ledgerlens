-- Create the three least-privilege roles required by docs/PRD.md section 8.
-- Passwords here are strictly for local Docker Compose development.
-- Production must create roles with rotated secrets outside this script.

DO $$
BEGIN
    IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'll_owner') THEN
        CREATE ROLE ll_owner LOGIN PASSWORD 'local_owner' NOSUPERUSER NOCREATEDB NOCREATEROLE NOBYPASSRLS;
    END IF;

    IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'll_app') THEN
        CREATE ROLE ll_app LOGIN PASSWORD 'local_app' NOSUPERUSER NOCREATEDB NOCREATEROLE NOBYPASSRLS;
    END IF;

    IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'll_system') THEN
        CREATE ROLE ll_system LOGIN PASSWORD 'local_system' NOSUPERUSER NOCREATEDB NOCREATEROLE BYPASSRLS;
    END IF;
END
$$;

GRANT CREATE, USAGE ON SCHEMA public TO ll_owner;
ALTER SCHEMA public OWNER TO ll_owner;

GRANT USAGE ON SCHEMA public TO ll_app;
GRANT USAGE ON SCHEMA public TO ll_system;

-- Ensure pgcrypto/uuid helpers exist if needed by migrations or manual queries
CREATE EXTENSION IF NOT EXISTS pgcrypto;

-- Default privileges for tables created by ll_owner during migrations.
-- Note: audit_events UPDATE/DELETE are explicitly revoked in migration 0001.
ALTER DEFAULT PRIVILEGES FOR ROLE ll_owner IN SCHEMA public
    GRANT SELECT, INSERT, UPDATE, DELETE ON TABLES TO ll_app;
ALTER DEFAULT PRIVILEGES FOR ROLE ll_owner IN SCHEMA public
    GRANT SELECT, INSERT, UPDATE, DELETE ON TABLES TO ll_system;
ALTER DEFAULT PRIVILEGES FOR ROLE ll_owner IN SCHEMA public
    GRANT USAGE, SELECT ON SEQUENCES TO ll_app;
ALTER DEFAULT PRIVILEGES FOR ROLE ll_owner IN SCHEMA public
    GRANT USAGE, SELECT ON SEQUENCES TO ll_system;
