-- Caché por huella del texto (issue #10). Aplicar después de 010.
-- Si el mismo texto ya se analizó con los mismos modelos activos, el backend reutiliza el
-- resultado en vez de correr los modelos. Solo el backend, con la clave secreta
-- (service_role), lee y escribe estas columnas.

alter table public.analisis
    -- sha256 del texto limpio completo (antes del recorte de cada modelo).
    add column huella_entrada text,
    -- Versiones activas al analizar (p. ej. «bilstm=v1;mbert=v2;combinacion=c1»). Solo se
    -- guarda si todos los modelos desplegados respondieron; al activar otra versión la
    -- clave deja de coincidir y el texto se analiza de nuevo.
    add column huella_modelos text,
    -- Análisis guardado del que se copió el resultado (null en los análisis normales).
    add column cache_de uuid references public.analisis(id) on delete set null;

create index analisis_cache_huella_idx
    on public.analisis (huella_entrada, huella_modelos, fecha desc)
    where huella_modelos is not null;

-- Crea el análisis (con la función de la 007) y guarda su huella en la misma transacción.
create function public.crear_analisis_con_huella(
    p_usuario_id uuid,
    p_url text,
    p_texto text,
    p_hash_texto text,
    p_comparacion text,
    p_resultados jsonb,
    p_resultado_unificado jsonb,
    p_texto_original text,
    p_fragmentos jsonb,
    p_texto_recortado boolean,
    p_huella_entrada text,
    p_huella_modelos text,
    p_cache_de uuid
) returns uuid
language plpgsql
security invoker
set search_path = ''
as $$
declare
    v_analisis_id uuid;
begin
    v_analisis_id := public.crear_analisis_con_fragmentos(
        p_usuario_id, p_url, p_texto, p_hash_texto, p_comparacion, p_resultados,
        p_resultado_unificado, p_texto_original, p_fragmentos, p_texto_recortado
    );
    update public.analisis
    set huella_entrada = p_huella_entrada,
        huella_modelos = p_huella_modelos,
        cache_de = p_cache_de
    where id = v_analisis_id;
    return v_analisis_id;
end;
$$;

revoke execute on function public.crear_analisis_con_huella(
    uuid, text, text, text, text, jsonb, jsonb, text, jsonb, boolean, text, text, uuid
) from public, anon, authenticated;
grant execute on function public.crear_analisis_con_huella(
    uuid, text, text, text, text, jsonb, jsonb, text, jsonb, boolean, text, text, uuid
) to service_role;

notify pgrst, 'reload schema';
