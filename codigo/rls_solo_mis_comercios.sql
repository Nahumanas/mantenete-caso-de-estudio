-- =============================================================================
-- Fragmento de: supabase/migrations/20261031000000_tablas_y_rls.sql
-- (repositorio privado de Mantenete; la primera migración del proyecto)
--
-- Row Level Security: cada dueño ve solo sus comercios, y cada fila de cada tabla pertenece a un comercio.
--
-- Lo que muestra:
--   · Una función SECURITY DEFINER con search_path vacío (evita que alguien la engañe con otro esquema).
--   · "(select auth.uid())" entre paréntesis: PostgreSQL la calcula UNA vez por consulta y no fila por fila,
--     así las políticas siguen rápidas con miles de ventas.
--   · La misma política aplicada en bucle a todas las tablas: una regla, un solo lugar.
--
-- Lección aprendida (auditoría de seguridad, noviembre 2026): las políticas estaban bien, pero los GRANT
-- al rol del navegador eran amplios. Un empleado con la sesión del dueño abierta podía escribir en tablas
-- que la API reservaba al jefe. El arreglo no fue tocar las políticas sino sacarle al navegador todo
-- permiso de escritura: hoy solo la API escribe, con un rol propio.
-- =============================================================================


/** El id de dueño del usuario que está conectado (null si no hay nadie). */
create or replace function privado.mi_dueno_id()
returns bigint
language sql stable security definer set search_path = ''
as $$
  select d.id from public.duenos d where d.usuario_id = (select auth.uid())
$$;

/**
 * Los comercios del usuario conectado. Es la base de todas las reglas RLS:
 * la base la calcula UNA vez por consulta (no fila por fila), así sigue rápida con muchas ventas.
 */
create or replace function privado.mis_comercios()
returns setof bigint
language sql stable security definer set search_path = ''
as $$
  select c.id
  from public.comercios c
  join public.duenos d on d.id = c.dueno_id
  where d.usuario_id = (select auth.uid())
$$;

revoke all on function privado.mi_dueno_id() from public;
revoke all on function privado.mis_comercios() from public;
grant execute on function privado.mi_dueno_id() to authenticated;

alter table public.comercios enable row level security;
create policy "mis comercios" on public.comercios
  for all to authenticated
  using (dueno_id = (select privado.mi_dueno_id()))
  with check (dueno_id = (select privado.mi_dueno_id()));

-- Todas las demás tablas: misma regla, "el comercio de la fila tiene que ser mío".
do $$
declare
  t text;
begin
  foreach t in array array[
    'empleados','productos','proveedores','cajas','ventas','ventas_detalle','relevos','ajustes_caja',
    'compras','compras_detalle','gastos','lotes','retiros','promos',
    'disciplinas','planes','reglas_gimnasio','socios','clases','reservas','cuotas','asistencias'
  ] loop
    execute format('alter table public.%I enable row level security', t);
    execute format(
      'create policy "solo mis comercios" on public.%I for all to authenticated
         using (comercio_id in (select privado.mis_comercios()))
         with check (comercio_id in (select privado.mis_comercios()))', t);
  end loop;
end;
$$;
