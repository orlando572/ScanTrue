-- Deshace backend/db/migrations/016_config_llm.sql. BORRA los proveedores, los parámetros y el
-- registro de cambios del LLM; la verificación vuelve a usar solo el .env.

drop function if exists public.activar_proveedor_llm(uuid);
drop table if exists public.config_llm_cambios;
drop table if exists public.config_llm_parametros;
drop table if exists public.config_llm_proveedores;

notify pgrst, 'reload schema';
