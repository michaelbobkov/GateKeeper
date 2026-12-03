-- GateKeeper initial schema (spec: docs/spec/services/api.md §6).
-- Applied with `supabase db push`; the test suite applies this same file to a fresh *_test database.

do $$
begin
  if not exists (select from pg_roles where rolname = 'gatekeeper_api') then
    create role gatekeeper_api nologin;
  end if;
end
$$;

create table public.builds (
  id           bigint generated always as identity primary key,
  external_id  text not null unique check (external_id ~ '^[A-Za-z0-9._:/-]{1,200}$'),
  change_id    text not null check (change_id ~ '^I[0-9a-f]{40}$'),
  patchset     integer not null check (patchset between 1 and 100000),
  commit_sha   text not null check (commit_sha ~ '^[0-9a-f]{40}$'),
  pylint_score numeric(4, 2) check (pylint_score between 0 and 10),
  coverage     numeric(5, 2) check (coverage between 0 and 100),
  duration_s   double precision not null check (duration_s between 0 and 86400),
  status       text not null check (status in ('passed', 'failed')),
  created_at   timestamptz not null default now()
);

create table public.test_results (
  id         bigint generated always as identity primary key,
  build_id   bigint not null references public.builds (id) on delete cascade,
  test_name  text not null check (char_length(test_name) between 1 and 1000),
  outcome    text not null check (outcome in ('passed', 'failed', 'error', 'skipped')),
  duration_s double precision not null check (duration_s between 0 and 86400)
);

-- trend per change and "latest build per change" (DISTINCT ON)
create index builds_change_created_idx on public.builds (change_id, created_at desc, id desc);
-- keyset pagination of the changes list and the flaky-test time window
create index builds_created_idx on public.builds (created_at desc, id desc);
-- FK join and per-build test counts
create index test_results_build_idx on public.test_results (build_id);

alter table public.builds enable row level security;
alter table public.builds force row level security;
alter table public.test_results enable row level security;
alter table public.test_results force row level security;

-- Supabase grants table privileges to these roles by default; GateKeeper exposes nothing through them.
revoke all on table public.builds, public.test_results from public, anon, authenticated, service_role;

grant usage on schema public to gatekeeper_api;
grant select, insert on table public.builds, public.test_results to gatekeeper_api;

create policy builds_select_api on public.builds for select to gatekeeper_api using (true);
create policy builds_insert_api on public.builds for insert to gatekeeper_api with check (true);
create policy test_results_select_api on public.test_results for select to gatekeeper_api using (true);
create policy test_results_insert_api on public.test_results for insert to gatekeeper_api with check (true);
