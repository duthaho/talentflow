\set ON_ERROR_STOP on
\set ECHO none
-- Read secrets into psql variables without putting them on the command line.
\getenv app_password POSTGRES_APP_PASSWORD
\getenv worker_password POSTGRES_WORKER_PASSWORD
\getenv migrator_password POSTGRES_MIGRATOR_PASSWORD

SELECT EXISTS (
  SELECT 1 FROM pg_roles WHERE rolname = 'talentflow' AND rolsuper
  UNION ALL
  SELECT 1 FROM pg_class c JOIN pg_namespace n ON n.oid = c.relnamespace
  WHERE n.nspname = 'public' AND pg_get_userbyid(c.relowner) <> 'talentflow_migrator'
  UNION ALL
  SELECT 1 FROM pg_proc p JOIN pg_namespace n ON n.oid = p.pronamespace
  WHERE n.nspname = 'public' AND pg_get_userbyid(p.proowner) <> 'talentflow_migrator'
) AS old_volume \gset
\if :old_volume
  \echo 'Legacy database ownership: recreate the volume (docker compose down -v), then up and seed. Back up local data first.'
  SELECT 1 / 0; -- ON_ERROR_STOP aborts before any role or ownership changes.
\endif

DO $$
BEGIN
  IF NOT EXISTS (SELECT FROM pg_roles WHERE rolname = 'talentflow_app') THEN
    CREATE ROLE talentflow_app;
  END IF;
  IF NOT EXISTS (SELECT FROM pg_roles WHERE rolname = 'talentflow_worker') THEN
    CREATE ROLE talentflow_worker;
  END IF;
  IF NOT EXISTS (SELECT FROM pg_roles WHERE rolname = 'talentflow_migrator') THEN
    CREATE ROLE talentflow_migrator;
  END IF;
END $$;
-- Always correct drift, including inherited privilege through memberships.
ALTER ROLE talentflow_app LOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE NOREPLICATION NOBYPASSRLS PASSWORD :'app_password';
ALTER ROLE talentflow_worker LOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE NOREPLICATION BYPASSRLS PASSWORD :'worker_password';
ALTER ROLE talentflow_migrator LOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE NOREPLICATION BYPASSRLS PASSWORD :'migrator_password';
SELECT format('REVOKE %I FROM %I', parent.rolname, member.rolname)
FROM pg_auth_members m JOIN pg_roles parent ON parent.oid = m.roleid
JOIN pg_roles member ON member.oid = m.member
WHERE member.rolname IN ('talentflow_app', 'talentflow_worker', 'talentflow_migrator')
   OR parent.rolname IN ('talentflow_app', 'talentflow_worker', 'talentflow_migrator')
\gexec
REVOKE CREATE ON SCHEMA public FROM PUBLIC;
ALTER SCHEMA public OWNER TO talentflow_migrator;
GRANT USAGE ON SCHEMA public TO talentflow_app, talentflow_worker;
SELECT format('GRANT CONNECT, CREATE ON DATABASE %I TO talentflow_migrator', current_database()) \gexec
SELECT format('GRANT CONNECT ON DATABASE %I TO talentflow_app, talentflow_worker', current_database()) \gexec
