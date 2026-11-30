-- Estado «Comprobada» y avisos (issue #20). Aplicar después de 016.
-- Avisos para quien subió el análisis cuando el LLM o un administrador lo comprueba, sus
-- preferencias y las suscripciones de Web Push. Solo el backend (service_role) lee y escribe; anon
-- y authenticated no tienen acceso.
--
--   * `huella` = tipo + resultado (`llm:contradicha`, `admin:corregido:real`). Guardar lo mismo
--     otra vez no crea un aviso; cambiar el resultado sí.
--   * `registrar_aviso` no crea nada si el aviso ya existía, si el dueño del análisis es un
--     invitado (auth.users.is_anonymous) o si tiene los avisos desactivados.
--   * La función es `security definer`: service_role no puede leer auth.users (comprobado en el
--     proyecto) y la función necesita saber si el dueño es invitado. Es segura porque solo
--     service_role puede ejecutarla, fija `search_path = ''` y solo escribe en public.avisos.
--   * El estado de la comprobación se sigue viendo en el historial aunque los avisos estén apagados.

create table if not exists public.avisos (
    id uuid primary key default gen_random_uuid(),
    usuario_id uuid not null references auth.users(id) on delete cascade,
    analisis_id uuid not null references public.analisis(id) on delete cascade,
    tipo text not null check (tipo in ('comprobada_llm', 'comprobada_admin')),
    huella text not null check (char_length(huella) between 1 and 200),
    creado_en timestamptz not null default now(),
    -- null = no leído
    leido_en timestamptz,
    unique (analisis_id, huella)
);

create index if not exists avisos_usuario_idx on public.avisos (usuario_id, creado_en desc, id desc);
create index if not exists avisos_no_leidos_idx on public.avisos (usuario_id) where leido_en is null;

create table if not exists public.preferencias_avisos (
    usuario_id uuid primary key references auth.users(id) on delete cascade,
    activos boolean not null default true,
    actualizado_en timestamptz not null default now()
);

create table if not exists public.suscripciones_push (
    id uuid primary key default gen_random_uuid(),
    usuario_id uuid not null references auth.users(id) on delete cascade,
    endpoint text not null unique check (char_length(endpoint) between 1 and 2048),
    p256dh text not null check (char_length(p256dh) between 1 and 256),
    auth text not null check (char_length(auth) between 1 and 256),
    creado_en timestamptz not null default now(),
    ultimo_envio timestamptz
);

create index if not exists suscripciones_push_usuario_idx on public.suscripciones_push (usuario_id);

alter table public.avisos enable row level security;
alter table public.preferencias_avisos enable row level security;
alter table public.suscripciones_push enable row level security;

revoke all on public.avisos from anon, authenticated;
revoke all on public.preferencias_avisos from anon, authenticated;
revoke all on public.suscripciones_push from anon, authenticated;
grant select, insert, update, delete on public.avisos to service_role;
grant select, insert, update, delete on public.preferencias_avisos to service_role;
grant select, insert, update, delete on public.suscripciones_push to service_role;

-- Crea el aviso y devuelve su id; null si ya existía, si el dueño es invitado o si tiene los
-- avisos desactivados (o si el análisis ya no existe).
create or replace function public.registrar_aviso(p_analisis_id uuid, p_tipo text, p_huella text)
returns uuid
language plpgsql
security definer
set search_path = ''
as $$
declare
    v_usuario uuid;
    v_anonimo boolean;
    v_activos boolean;
    v_id uuid;
begin
    select a.usuario_id into v_usuario from public.analisis as a where a.id = p_analisis_id;
    if v_usuario is null then
        return null;
    end if;

    select coalesce(u.is_anonymous, false) into v_anonimo from auth.users as u where u.id = v_usuario;
    if not found or v_anonimo then
        return null;
    end if;

    select p.activos into v_activos from public.preferencias_avisos as p where p.usuario_id = v_usuario;
    if v_activos is false then
        return null;
    end if;

    insert into public.avisos (usuario_id, analisis_id, tipo, huella)
    values (v_usuario, p_analisis_id, p_tipo, p_huella)
    on conflict (analisis_id, huella) do nothing
    returning id into v_id;
    return v_id;
end;
$$;

revoke execute on function public.registrar_aviso(uuid, text, text) from public, anon, authenticated;
grant execute on function public.registrar_aviso(uuid, text, text) to service_role;

notify pgrst, 'reload schema';
