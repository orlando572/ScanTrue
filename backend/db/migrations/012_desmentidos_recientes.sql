
-- Desmentidos recientes de la portada (issue #13). Aplicar después de 011.
-- Las noticias que un administrador confirmó como falsas, ordenadas por cuántas veces se
-- consultó el mismo texto (análisis con el mismo hash_texto) en los últimos p_dias días.
-- Devuelve solo ids y recuentos: nunca el usuario que consultó. El backend lee el resto de
-- cada caso con la clave secreta (service_role), igual que el resto de la web pública.
--
--   * Cuenta la última revisión (aprobada o corregida) de cada texto: si un administrador
--     la cambia a «real», la noticia deja de aparecer.
--   * Un caso oculto no aparece.
--   * Un texto sin ninguna consulta en la ventana no aparece (no es «reciente»).

create function public.desmentidos_recientes(
    p_limite integer default 6,
    p_dias integer default 30
) returns table (analisis_id uuid, consultas bigint)
language sql
stable
set search_path = ''
as $$
    with ultimas as (
        select distinct on (a.hash_texto)
               a.id, a.hash_texto, a.oculto, r.etiqueta_final, r.fecha as revisado_en
        from public.revisiones as r
        join public.analisis as a on a.id = r.analisis_id
        where r.decision in ('aprobado', 'corregido')
        order by a.hash_texto, r.fecha desc, a.id desc
    )
    select u.id, count(x.id) as consultas
    from ultimas as u
    join public.analisis as x
      on x.hash_texto = u.hash_texto
     and x.fecha >= now() - make_interval(days => p_dias)
    where u.etiqueta_final = 'falsa' and not u.oculto
    group by u.id, u.revisado_en
    order by count(x.id) desc, u.revisado_en desc, u.id
    limit least(greatest(coalesce(p_limite, 6), 1), 50);
$$;

revoke execute on function public.desmentidos_recientes(integer, integer)
    from public, anon, authenticated;
grant execute on function public.desmentidos_recientes(integer, integer) to service_role;

notify pgrst, 'reload schema';
