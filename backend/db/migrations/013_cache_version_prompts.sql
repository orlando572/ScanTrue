-- Caché de verificaciones por versión del prompt (issue #12). Aplicar después de 012.
-- copiar_verificacion_web solo copia una verificación hecha con la misma versión del prompt que
-- usa el backend (p_version, p. ej. 'ligera-v5'); así un cambio de prompt o de formato no reutiliza
-- resultados viejos. Se reemplaza la firma de un argumento: sin la migración el backend recibe 404
-- y verifica sin copiar.

drop function if exists public.copiar_verificacion_web(uuid);

create function public.copiar_verificacion_web(p_analisis_id uuid, p_version text)
returns boolean
language plpgsql
security invoker
set search_path = ''
as $$
declare
    v_origen public.verificaciones_web%rowtype;
begin
    select o.* into v_origen
    from public.analisis as actual
    join public.analisis as otro
        on otro.hash_texto = actual.hash_texto and otro.id <> actual.id
    join public.verificaciones_web as o on o.analisis_id = otro.id
    where actual.id = p_analisis_id
      and o.estado = 'completada'
      and o.terminado_en is not null
      and o.version_prompts is not distinct from p_version
      and o.terminado_en >= now() - case
              when o.conclusion in ('evidencia_insuficiente', 'no_comprobada') then interval '7 days'
              else interval '30 days'
          end
    order by o.terminado_en desc
    limit 1;

    if not found then
        return false;
    end if;

    update public.verificaciones_web
    set estado = 'completada',
        conclusion = v_origen.conclusion,
        resumen = v_origen.resumen,
        afirmaciones = v_origen.afirmaciones,
        fuentes = v_origen.fuentes,
        modelo_llm = v_origen.modelo_llm,
        version_prompts = v_origen.version_prompts,
        copiada_de = v_origen.analisis_id,
        terminado_en = v_origen.terminado_en,
        ultimo_error = null,
        actualizado_en = now()
    where analisis_id = p_analisis_id
      and estado = 'en_proceso';
    return found;
end;
$$;

revoke execute on function public.copiar_verificacion_web(uuid, text)
    from public, anon, authenticated;
grant execute on function public.copiar_verificacion_web(uuid, text) to service_role;

notify pgrst, 'reload schema';
