-- =============================================================================
-- Fragmento de: supabase/migrations/20261207000000_cola_facturas_sin_tomar_dos_veces.sql
-- (repositorio privado de Mantenete, copiado sin cambios en la función)
--
-- La cola de facturas vive en PostgreSQL. El trabajador de fondo llama a esta función en cada vuelta
-- y se lleva las facturas que ya pueden salir, reservándolas 3 minutos.
--
-- Lo que muestra:
--   · FOR UPDATE SKIP LOCKED: si otro servidor está tomando una fila en este instante, se saltea sin esperar.
--   · row_number() OVER (PARTITION BY comercio): hasta 4 por comercio, para que uno con mucha cola
--     no deje esperando a los demás (reparto justo).
--   · El bug que arregla esta migración (ver el comentario de abajo): una prueba que fallaba "a veces"
--     mostró que dos servidores podían tomar la misma factura.
-- =============================================================================
--
--
-- privado.trabajador_tomar (cambiada en la prioridad 5 para repartir 4 por comercio) elegía las facturas en dos
-- pasos: primero arma la lista de candidatas (las que ya pueden salir) y después las traba con "skip locked".
-- La condición "ya puede salir" (proximo_intento <= now()) quedó solo en el primer paso.
--
-- Por qué importa: si dos servidores toman casi a la vez (pasa en cada deploy de Render), el segundo arma su lista
-- con la foto de la base de ANTES de que el primero termine. Cuando llega a trabar una fila que el primero ya tomó
-- y guardó, Postgres vuelve a mirar la fila nueva, pero solo revisa las condiciones de ESE paso ("el id está en la
-- lista"), que siguen siendo ciertas. Resultado: los dos servidores se llevan la misma factura. ARCA igual no la
-- factura dos veces (turno por punto de venta, una sola "enviando" y la consulta antes de reintentar), pero uno de
-- los dos choca, la deja para dentro de 30 segundos y la cola avanza más lento.
--
-- Arreglo: repetir la condición en el paso que traba. Así, si otro servidor la tomó mientras tanto, la fila nueva
-- ya no cumple (su próximo intento quedó 3 minutos adelante) y se saltea.
--
-- No borra ni cambia ningún dato. No hay variables nuevas.

create or replace function privado.trabajador_tomar(p_limite integer)
returns setof public.facturas
language plpgsql security definer set search_path = ''
as $$
begin
  return query
  with candidatas as (
    -- Las que ya pueden salir, numeradas dentro de cada comercio (de la más vieja a la más nueva)
    select f.id, f.proximo_intento,
           row_number() over (partition by f.comercio_id order by f.proximo_intento, f.id) as turno
    from public.facturas f
    where f.estado in ('pendiente', 'enviando') and f.proximo_intento <= now()
      and privado.trabajador_puede(f.comercio_id)
      and not (f.estado = 'pendiente' and f.tipo = 'factura_c'
               and exists (select 1 from public.ventas v where v.id = f.venta_id and v.anulada is not null))
  ),
  elegidas as (
    -- Hasta 4 por comercio en cada vuelta: un comercio con mucha cola no deja esperando a los demás.
    -- Las condiciones de estado y de tiempo se repiten acá: es lo que Postgres vuelve a mirar si otro servidor
    -- tomó la fila mientras tanto (ver arriba).
    select f.id from public.facturas f
    where f.id in (select c.id from candidatas c where c.turno <= 4
                   order by c.turno, c.proximo_intento, c.id
                   limit least(greatest(p_limite, 1), 50))
      and f.estado in ('pendiente', 'enviando') and f.proximo_intento <= now()
    order by f.proximo_intento, f.id
    for update of f skip locked
  )
  update public.facturas f set proximo_intento = now() + interval '3 minutes'
  from elegidas e where f.id = e.id
  returning f.*;
end;
$$;
revoke all on function privado.trabajador_tomar(integer) from public;
grant execute on function privado.trabajador_tomar(integer) to mantenete_trabajador;
