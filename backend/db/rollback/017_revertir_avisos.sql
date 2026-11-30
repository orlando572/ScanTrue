-- Deshace backend/db/migrations/017_avisos.sql. BORRA los avisos, las preferencias y las
-- suscripciones de push; el estado de la comprobación se sigue calculando desde el historial.

drop function if exists public.registrar_aviso(uuid, text, text);
drop table if exists public.suscripciones_push;
drop table if exists public.preferencias_avisos;
drop table if exists public.avisos;

notify pgrst, 'reload schema';
