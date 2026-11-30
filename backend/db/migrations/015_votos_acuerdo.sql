-- «¿Estás de acuerdo?» (issue #17). Aplicar después de 014.
-- Cada persona (también un invitado) da un voto por análisis y puede cambiarlo. El panel de
-- administración ordena los casos por el desacuerdo de la gente con el resultado.
--
-- Se puede ejecutar más de una vez: esta migración se escribió primero con el número 013 y ya se
-- aplicó con ese nombre en el Supabase compartido (develop usa la 013 y la 014 para la verificación
-- ligera). En esa base no cambia nada; en una base nueva crea todo.
--
--   * Escribe y lee el backend con la clave secreta (service_role), después de comprobar la
--     sesión: el análisis votado puede ser de otra persona, y la política RLS de `analisis`
--     solo deja ver los propios, así que la base no puede validarlo desde el cliente.
--   * La persona solo puede leer su propio voto con su sesión (política de abajo).
--   * Los contadores viven en `analisis` para ordenar con una consulta simple, como `discrepa`.

create table if not exists public.votos_acuerdo (
    analisis_id uuid not null references public.analisis(id) on delete cascade,
    usuario_id uuid not null references auth.users(id) on delete cascade,
    de_acuerdo boolean not null,
    fecha timestamptz not null default now(),
    -- Un voto por persona y análisis.
    primary key (analisis_id, usuario_id)
);

alter table public.votos_acuerdo enable row level security;

revoke all on public.votos_acuerdo from anon, authenticated;
grant select on public.votos_acuerdo to authenticated;
grant select, insert, update, delete on public.votos_acuerdo to service_role;

drop policy if exists votos_leer_propio on public.votos_acuerdo;
create policy votos_leer_propio on public.votos_acuerdo for select
    to authenticated using (usuario_id = (select auth.uid()));

-- Contadores del análisis. `desacuerdo` es la parte de los votos que está en contra (0 a 1);
-- sin votos queda vacío y va al final del orden.
alter table public.analisis
    add column if not exists votos_total integer not null default 0 check (votos_total >= 0),
    add column if not exists votos_en_contra integer not null default 0 check (votos_en_contra >= 0);

alter table public.analisis drop constraint if exists analisis_votos_validos;
alter table public.analisis
    add constraint analisis_votos_validos check (votos_en_contra <= votos_total);

alter table public.analisis
    add column if not exists desacuerdo double precision
        generated always as (
            case when votos_total > 0 then votos_en_contra::double precision / votos_total end
        ) stored;

-- Panel: más desacuerdo primero (porcentaje en contra y, a igualdad, más votos).
create index if not exists analisis_desacuerdo_idx
    on public.analisis (desacuerdo desc nulls last, votos_total desc, fecha desc, id desc);

-- Recuenta los votos del análisis tras cada cambio (contar es más robusto que sumar y restar).
-- Corre con los permisos del dueño porque el backend no puede escribir en `analisis`.
create or replace function public.actualizar_votos_analisis()
returns trigger
language plpgsql
security definer
set search_path = ''
as $$
declare
    v_analisis_id uuid := coalesce(new.analisis_id, old.analisis_id);
begin
    update public.analisis as a
    set votos_total = (
            select count(*) from public.votos_acuerdo as v where v.analisis_id = v_analisis_id
        ),
        votos_en_contra = (
            select count(*) from public.votos_acuerdo as v
            where v.analisis_id = v_analisis_id and not v.de_acuerdo
        )
    where a.id = v_analisis_id;
    return null;
end;
$$;

revoke execute on function public.actualizar_votos_analisis() from public, anon, authenticated;

drop trigger if exists votos_acuerdo_contadores on public.votos_acuerdo;
create trigger votos_acuerdo_contadores
    after insert or update or delete on public.votos_acuerdo
    for each row execute function public.actualizar_votos_analisis();

notify pgrst, 'reload schema';
