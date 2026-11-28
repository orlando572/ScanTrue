
-- Deshace backend/db/migrations/015_votos_acuerdo.sql. BORRA todos los votos guardados.

drop trigger if exists votos_acuerdo_contadores on public.votos_acuerdo;
drop function if exists public.actualizar_votos_analisis();

drop index if exists public.analisis_desacuerdo_idx;
alter table public.analisis
    drop column if exists desacuerdo,
    drop constraint if exists analisis_votos_validos,
    drop column if exists votos_en_contra,
    drop column if exists votos_total;

drop table if exists public.votos_acuerdo;

notify pgrst, 'reload schema';
