#!/bin/sh
# Creates the migrator (owns the schema) and the app user (data privileges only).
set -eu

psql -v ON_ERROR_STOP=1 \
     --username "$POSTGRES_USER" --dbname "$POSTGRES_DB" \
     -v db="$POSTGRES_DB" \
     -v migrator_pw="$(cat /run/secrets/db_migrator_password)" \
     -v app_pw="$(cat /run/secrets/db_app_password)" <<'SQL'
CREATE ROLE risk_migrator LOGIN PASSWORD :'migrator_pw';
CREATE ROLE risk_app      LOGIN PASSWORD :'app_pw';

-- The migrator owns the database and the schema: may CREATE/ALTER/DROP
ALTER DATABASE :"db" OWNER TO risk_migrator;
ALTER SCHEMA public OWNER TO risk_migrator;

-- Nobody but our two users may connect
REVOKE ALL ON DATABASE :"db" FROM PUBLIC;
GRANT CONNECT ON DATABASE :"db" TO risk_migrator, risk_app;

-- The app user: data only, never schema
GRANT USAGE ON SCHEMA public TO risk_app;
ALTER DEFAULT PRIVILEGES FOR ROLE risk_migrator IN SCHEMA public
  GRANT SELECT, INSERT, UPDATE, DELETE ON TABLES TO risk_app;
ALTER DEFAULT PRIVILEGES FOR ROLE risk_migrator IN SCHEMA public
  GRANT USAGE, SELECT ON SEQUENCES TO risk_app;
SQL
