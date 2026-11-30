-- Módulo de LLM en la administración (issue #18). Aplicar después de 015.
-- Proveedores del LLM de la verificación, parámetros y registro de cambios. Solo el backend
-- (service_role) lee y escribe; anon y authenticated no tienen acceso.
--
--   * La clave de API se guarda cifrada (Fernet, llave LLM_CONFIG_SECRET del .env del backend).
--     Nunca sale hacia la web: solo `tiene_clave` y `clave_ultimos4`.
--   * Sin proveedor activo, o sin fila de parámetros, la verificación usa el .env como antes.

create table if not exists public.config_llm_proveedores (
    id uuid primary key default gen_random_uuid(),
    nombre text not null check (char_length(nombre) between 1 and 60),
    base_url text not null check (base_url ~* '^https?://[^[:space:]]+$' and char_length(base_url) <= 500),
    modelo text not null check (char_length(modelo) between 1 and 120),
    clave_cifrada text,
    clave_ultimos4 text check (clave_ultimos4 is null or char_length(clave_ultimos4) = 4),
    tiene_clave boolean generated always as (clave_cifrada is not null) stored,
    cuerpo_extra jsonb check (cuerpo_extra is null or jsonb_typeof(cuerpo_extra) = 'object'),
    activo boolean not null default false,
    creado_en timestamptz not null default now(),
    actualizado_en timestamptz not null default now()
);

create unique index if not exists config_llm_proveedores_nombre_idx
    on public.config_llm_proveedores (lower(nombre));
-- Solo uno activo a la vez.
create unique index if not exists config_llm_proveedores_activo_idx
    on public.config_llm_proveedores (activo) where activo;

-- Una sola fila (id = 1). Sin fila, valen el .env y los valores de siempre.
create table if not exists public.config_llm_parametros (
    id smallint primary key default 1 check (id = 1),
    temperatura double precision not null default 0 check (temperatura between 0 and 2),
    max_tokens integer not null default 800 check (max_tokens between 16 and 8192),
    timeout_segundos double precision not null default 120 check (timeout_segundos between 1 and 600),
    verificacion_activa boolean not null default true,
    actualizado_en timestamptz not null default now()
);

-- Quién cambió qué y cuándo. Nunca guarda la clave, ni siquiera cifrada.
create table if not exists public.config_llm_cambios (
    id bigint generated always as identity primary key,
    usuario_id uuid,
    correo text,
    accion text not null,
    detalle jsonb not null default '{}'::jsonb,
    fecha timestamptz not null default now()
);

create index if not exists config_llm_cambios_fecha_idx on public.config_llm_cambios (fecha desc, id desc);

alter table public.config_llm_proveedores enable row level security;
alter table public.config_llm_parametros enable row level security;
alter table public.config_llm_cambios enable row level security;

revoke all on public.config_llm_proveedores from anon, authenticated;
revoke all on public.config_llm_parametros from anon, authenticated;
revoke all on public.config_llm_cambios from anon, authenticated;
grant select, insert, update, delete on public.config_llm_proveedores to service_role;
grant select, insert, update, delete on public.config_llm_parametros to service_role;
grant select, insert on public.config_llm_cambios to service_role;

-- Activa un proveedor y apaga el anterior en la misma transacción. False si no existe.
create or replace function public.activar_proveedor_llm(p_id uuid)
returns boolean
language plpgsql
security invoker
set search_path = ''
as $$
begin
    if not exists (select 1 from public.config_llm_proveedores where id = p_id) then
        return false;
    end if;
    update public.config_llm_proveedores set activo = false, actualizado_en = now()
    where activo and id <> p_id;
    update public.config_llm_proveedores set activo = true, actualizado_en = now()
    where id = p_id and not activo;
    return true;
end;
$$;

revoke execute on function public.activar_proveedor_llm(uuid) from public, anon, authenticated;
grant execute on function public.activar_proveedor_llm(uuid) to service_role;

notify pgrst, 'reload schema';
