-- Run once in the band's Supabase SQL editor. Never place service_role keys in Streamlit.
create extension if not exists pgcrypto;
create table if not exists public.bands (
 id uuid primary key default gen_random_uuid(),
 name text not null,
 owner uuid not null references auth.users(id),
 workspace jsonb not null default '{"songs":[],"sets":[],"occasion_presets":{},"setlist_history":[]}'::jsonb,
 version integer not null default 1
);
create table if not exists public.band_members (
 band_id uuid not null references public.bands(id) on delete cascade,
 user_id uuid not null references auth.users(id) on delete cascade,
 primary key (band_id, user_id)
);
alter table public.bands enable row level security;
alter table public.band_members enable row level security;
revoke all on public.bands, public.band_members from anon;
grant select on public.bands, public.band_members to authenticated;

-- Security-definer helpers avoid recursive RLS policy evaluation.
create or replace function public.is_band_member(p_band uuid)
returns boolean language sql stable security definer set search_path = '' as $$
 select auth.uid() is not null and exists (
   select 1 from public.band_members where band_id=p_band and user_id=auth.uid()
 );
$$;
create or replace function public.is_band_owner(p_band uuid)
returns boolean language sql stable security definer set search_path = '' as $$
 select auth.uid() is not null and exists (
   select 1 from public.bands where id=p_band and owner=auth.uid()
 );
$$;
revoke all on function public.is_band_member(uuid) from public;
revoke all on function public.is_band_owner(uuid) from public;
grant execute on function public.is_band_member(uuid) to authenticated;
grant execute on function public.is_band_owner(uuid) to authenticated;

-- Restrict reads to one's band. No direct client writes.
drop policy if exists bands_select on public.bands;
create policy bands_select on public.bands for select to authenticated
 using (public.is_band_member(id) or owner = (select auth.uid()));
drop policy if exists members_select on public.band_members;
create policy members_select on public.band_members for select to authenticated
 using (user_id = (select auth.uid()) or public.is_band_owner(band_id));

create or replace function public.create_band_workspace(p_name text)
returns uuid language plpgsql security definer set search_path = '' as $$
declare new_id uuid;
begin
 if auth.uid() is null then raise exception 'Login required'; end if;
 if length(trim(p_name)) < 1 or length(p_name) > 150 then raise exception 'Invalid band name'; end if;
 insert into public.bands(name,owner) values (trim(p_name),auth.uid()) returning id into new_id;
 insert into public.band_members(band_id,user_id) values (new_id,auth.uid());
 return new_id;
end $$;

create or replace function public.save_band_workspace(p_id uuid,p_expected integer,p_workspace jsonb)
returns integer language plpgsql security definer set search_path = '' as $$
declare result_version integer;
begin
 if auth.uid() is null then raise exception 'Login required'; end if;
 if not exists (select 1 from public.band_members
     where band_id=p_id and user_id=auth.uid()) then
   raise exception 'Not a member of this band';
 end if;
 if jsonb_typeof(p_workspace->'songs') != 'array' then
   raise exception 'Invalid workspace';
 end if;
 update public.bands set workspace = p_workspace, version = version + 1
   where id=p_id and version = p_expected returning version into result_version;
 return result_version;  -- NULL when another editor saved first
end $$;

-- Band owner can invite an existing authenticated user by their Supabase user UUID.
create or replace function public.add_band_member(p_band uuid, p_user uuid)
returns void language plpgsql security definer set search_path = '' as $$
begin
 if auth.uid() is null or not exists (
   select 1 from public.bands where id=p_band and owner=auth.uid()) then
   raise exception 'Only the owner may invite members';
 end if;
 insert into public.band_members(band_id,user_id)
   values(p_band,p_user) on conflict do nothing;
end $$;

revoke all on function public.create_band_workspace(text) from public;
revoke all on function public.save_band_workspace(uuid,integer,jsonb) from public;
revoke all on function public.add_band_member(uuid,uuid) from public;
grant execute on function public.create_band_workspace(text) to authenticated;
grant execute on function public.save_band_workspace(uuid,integer,jsonb) to authenticated;
grant execute on function public.add_band_member(uuid,uuid) to authenticated;
