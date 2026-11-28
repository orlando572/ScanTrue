-- Deshace backend/db/migrations/012_verificacion_ligera.sql.
-- ATENCIÓN: las filas con los valores nuevos (verdadera, falsa, enganosa, no_comprobada) no
-- cumplen la restricción antigua; se convierten a su equivalente de la versión 1 antes de
-- restaurarla (la distinción entre «verdadera» y «respaldada», etc. se pierde).
-- Antes de ejecutarlo, apagar el trabajador (VERIFICATION_ENABLED sin definir).

update public.verificaciones_web
set conclusion = case conclusion
        when 'verdadera' then 'respaldada'
        when 'falsa' then 'contradicha'
        when 'enganosa' then 'fuera_de_contexto'
        when 'no_comprobada' then 'evidencia_insuficiente'
    end
where conclusion in ('verdadera', 'falsa', 'enganosa', 'no_comprobada');

alter table public.verificaciones_web
    drop constraint if exists verificaciones_web_conclusion_check;
alter table public.verificaciones_web
    add constraint verificaciones_web_conclusion_check
    check (conclusion is null or conclusion in
           ('respaldada', 'contradicha', 'fuera_de_contexto', 'evidencia_insuficiente'));

-- Función de la migración 009 (vigencia de 7 días solo para evidencia_insuficiente).
create or replace function public.copiar_verificacion_web(p_analisis_id uuid)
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
      and o.terminado_en >= now() - case
              when o.conclusion = 'evidencia_insuficiente' then interval '7 days'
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

revoke execute on function public.copiar_verificacion_web(uuid)
    from public, anon, authenticated;
grant execute on function public.copiar_verificacion_web(uuid) to service_role;

notify pgrst, 'reload schema';
