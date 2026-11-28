
-- Deshace backend/db/migrations/012_desmentidos_recientes.sql. No toca ningún dato.

drop function if exists public.desmentidos_recientes(integer, integer);

notify pgrst, 'reload schema';
