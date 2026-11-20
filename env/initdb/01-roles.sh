#!/bin/sh
# Opretter migrator (ejer skemaet) og app-bruger (kun data-rettigheder).
set -eu

psql -v ON_ERROR_STOP=1 \
     --username "$POSTGRES_USER" --dbname "$POSTGRES_DB" \
     -v db="$POSTGRES_DB" \
     -v migrator_pw="$(cat /run/secrets/db_migrator_password)" \
     -v app_pw="$(cat /run/secrets/db_app_password)" <<'SQL'
CREATE ROLE risk_migrator LOGIN PASSWORD :'migrator_pw';
CREATE ROLE risk_app      LOGIN PASSWORD :'app_pw';

-- Migratoren ejer databasen og skemaet: må CREATE/ALTER/DROP
ALTER DATABASE :"db" OWNER TO risk_migrator;
ALTER SCHEMA public OWNER TO risk_migrator;

-- Ingen andre end vores to brugere må forbinde
REVOKE ALL ON DATABASE :"db" FROM PUBLIC;
GRANT CONNECT ON DATABASE :"db" TO risk_migrator, risk_app;

-- App-brugeren: kun data, aldrig skema
GRANT USAGE ON SCHEMA public TO risk_app;
ALTER DEFAULT PRIVILEGES FOR ROLE risk_migrator IN SCHEMA public
  GRANT SELECT, INSERT, UPDATE, DELETE ON TABLES TO risk_app;
ALTER DEFAULT PRIVILEGES FOR ROLE risk_migrator IN SCHEMA public
  GRANT USAGE, SELECT ON SEQUENCES TO risk_app;
SQL
