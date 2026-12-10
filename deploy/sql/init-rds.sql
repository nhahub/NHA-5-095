-- PipeMind PostgreSQL RDS initialization script
-- Execute as the RDS master user (pipemind_admin) against the 'postgres' database
-- after replacing CHANGE_THIS_STRONG_APP_PASSWORD before execution.
-- Usage:
--   psql "host=pipemind-postgres.ct8eyyya28mu.eu-north-1.rds.amazonaws.com port=5432 dbname=postgres user=pipemind_admin sslmode=verify-full sslrootcert=/etc/ssl/rds/global-bundle.pem" -f deploy/sql/init-rds.sql

DO $$
BEGIN
    IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'pipemind_app') THEN
        CREATE ROLE pipemind_app WITH LOGIN PASSWORD 'CHANGE_THIS_STRONG_APP_PASSWORD';
    END IF;
END
$$;

SELECT 'CREATE DATABASE pipemind OWNER pipemind_app'
WHERE NOT EXISTS (SELECT 1 FROM pg_database WHERE datname = 'pipemind')\gexec

\connect pipemind

GRANT ALL PRIVILEGES ON DATABASE pipemind TO pipemind_app;
ALTER SCHEMA public OWNER TO pipemind_app;
GRANT USAGE, CREATE ON SCHEMA public TO pipemind_app;

ALTER DEFAULT PRIVILEGES IN SCHEMA public
    GRANT SELECT, INSERT, UPDATE, DELETE ON TABLES TO pipemind_app;
ALTER DEFAULT PRIVILEGES IN SCHEMA public
    GRANT USAGE, SELECT, UPDATE ON SEQUENCES TO pipemind_app;
