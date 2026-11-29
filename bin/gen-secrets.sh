#!/usr/bin/env bash
# Generates random secrets for one environment. Runs only once per environment.
set -euo pipefail

ENV_NAME="${1:?Usage: gen-secrets.sh prod|dev}"
case "$ENV_NAME" in prod|dev) ;; *) echo "Unknown environment: $ENV_NAME" >&2; exit 1 ;; esac

DIR="/opt/risk/$ENV_NAME/secrets"
if [[ -e "$DIR" ]]; then
  echo "$DIR already exists - aborting so existing secrets are not overwritten." >&2
  exit 1
fi

umask 077
install -d -m 700 "$DIR"

# URL-safe random values (no ; = / + that could break a connection string)
rand() { openssl rand -base64 48 | tr -d '\n/+=' | cut -c1-40; }

PG_SUPER="$(rand)"
PG_MIGRATOR="$(rand)"
PG_APP="$(rand)"
JWT_KEY="$(openssl rand -base64 48 | tr -d '\n')"
DB=risk
OPTS="GSS Encryption Mode=Disable"

printf '%s' "$PG_SUPER"    > "$DIR/postgres_password"
printf '%s' "$PG_MIGRATOR" > "$DIR/db_migrator_password"
printf '%s' "$PG_APP"      > "$DIR/db_app_password"
printf 'Host=db;Port=5432;Database=%s;Username=risk_migrator;Password=%s;%s' "$DB" "$PG_MIGRATOR" "$OPTS" > "$DIR/migrator_connection"
printf 'Host=db;Port=5432;Database=%s;Username=risk_app;Password=%s;%s'      "$DB" "$PG_APP"      "$OPTS" > "$DIR/api_connection"
printf '%s' "$JWT_KEY"     > "$DIR/jwt_key"

# The Postgres container runs as uid 70, the .NET containers as uid 1654
chown 70:70     "$DIR/postgres_password" "$DIR/db_migrator_password" "$DIR/db_app_password"
chown 1654:1654 "$DIR/migrator_connection" "$DIR/api_connection" "$DIR/jwt_key"
chmod 400 "$DIR"/*

echo "Secrets created in $DIR:"
ls -l "$DIR"
