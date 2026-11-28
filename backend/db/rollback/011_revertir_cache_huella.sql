-- Deshace backend/db/migrations/011_cache_huella.sql.
-- Los análisis se conservan; solo se pierden las huellas de la caché y el vínculo cache_de.

drop function if exists public.crear_analisis_con_huella(
    uuid, text, text, text, text, jsonb, jsonb, text, jsonb, boolean, text, text, uuid
);
drop index if exists public.analisis_cache_huella_idx;
alter table public.analisis
    drop column if exists cache_de,
    drop column if exists huella_modelos,
    drop column if exists huella_entrada;

notify pgrst, 'reload schema';
