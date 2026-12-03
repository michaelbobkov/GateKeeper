#!/usr/bin/env sh
# First start of postgres-dev: create the Supabase base roles as stubs, apply the same migrations as
# production, and create the API login role (password from GATEKEEPER_APP_PASSWORD).
set -eu

psql -v ON_ERROR_STOP=1 --username postgres --dbname gatekeeper <<'SQL'
do $$
begin
  if not exists (select from pg_roles where rolname = 'anon') then create role anon nologin; end if;
  if not exists (select from pg_roles where rolname = 'authenticated') then create role authenticated nologin; end if;
  if not exists (select from pg_roles where rolname = 'service_role') then create role service_role nologin; end if;
end
$$;
SQL

for migration in /migrations/*.sql; do
  echo "applying $migration"
  psql -v ON_ERROR_STOP=1 --username postgres --dbname gatekeeper --file "$migration"
done

psql -v ON_ERROR_STOP=1 --username postgres --dbname gatekeeper \
  --set app_password="$GATEKEEPER_APP_PASSWORD" <<'SQL'
create role gatekeeper_app login password :'app_password';
grant gatekeeper_api to gatekeeper_app;
SQL
