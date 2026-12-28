#!/bin/sh
set -eu
psql -v ON_ERROR_STOP=1 --username postgres --dbname postgres --set=app_password="$POSTGRES_APP_PASSWORD" <<'SQL'
CREATE ROLE farewander LOGIN PASSWORD :'app_password' NOSUPERUSER NOCREATEDB NOCREATEROLE NOREPLICATION;
CREATE DATABASE farewander OWNER farewander;
REVOKE ALL ON DATABASE farewander FROM PUBLIC;
SQL
