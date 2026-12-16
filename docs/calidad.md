# Calidad: pruebas, carga y seguridad

## Pruebas automáticas

| Tipo | Herramienta | Cuántas | Qué cubren |
|---|---|---|---|
| Lógica del frontend | Vitest | 231 | Arqueo de caja y relevos, promos, stock, reportes, cuotas del gimnasio, fechas, PIN, importar Excel, factura simulada |
| API | pytest contra **PostgreSQL real** | 268 | Cada ruta, permisos de jefe y empleado, RLS, cifrado, concurrencia, factura ARCA con un ARCA falso, Mercado Pago, Telegram, respaldo |
| Navegador real | Playwright (Chrome) | 3 | Corta internet a propósito, cobra, recarga sin internet y comprueba que al volver la venta se manda **una sola vez** |
| Migraciones | Supabase CLI en CI | todas | Aplica las 31 migraciones desde cero en un PostgreSQL limpio, con TLS, igual que en producción |

GitHub Actions corre todo en cada PR y en cada cambio que llega a `main`. Las pruebas de la API no usan
mocks de la base: levantan PostgreSQL de verdad, porque los errores que más me importan (RLS, bloqueos,
transacciones) no aparecen con una base falsa.

**Ejemplo de prueba que encontró un bug real:** la de dos servidores tomando facturas a la vez fallaba una vez
cada tanto. La investigué en lugar de reintentarla hasta que pasara, y encontré que con `SKIP LOCKED` el filtro
de tiempo tenía que repetirse en el paso que traba la fila. Ver [la prueba](../codigo/test_dos_servidores.py)
y [el arreglo](../codigo/cola_facturas_skip_locked.sql).

## Prueba de carga

Con **Locust** simulé comercios usando la caja, el stock y los reportes a la vez.

| Escenario | Resultado |
|---|---|
| Local, 100 usuarios, con 120 ms de latencia simulada entre API y base | Antes: una venta tardaba **1,8 s**. Después de agrupar consultas: **0,25 s**. p95 general **0,42 s**, 0 errores |
| Servidor real en plan gratis, 20 usuarios desde Argentina | p95 0,71 s, 0 errores |

**Qué encontré.** Una venta hacía unos 15 viajes a la base. Con la API y la base en regiones distintas, cada
viaje suma latencia. Tenía dos caminos: mudar la API al lado de la base o hacer menos viajes. Elegí hacer menos
viajes (la venta pasó a 2, con CTEs que guardan venta, renglones y stock en una sola consulta) porque arregla el
problema de raíz, sin depender de dónde esté cada servicio.

**Qué decidí.** El plan gratis alcanza para la demo y los primeros comercios. Antes del primer cliente que pague,
el servidor pasa a un plan pago y repito la prueba.

En la prueba de **concurrencia** (8 hilos vendiendo y comprando el mismo producto a la vez) apareció un
**deadlock** entre venta y compra: las dos trababan el comercio con `FOR UPDATE` y se esperaban en círculo. Lo resolví con un bloqueo más fino (`FOR NO KEY UPDATE`), que sigue ordenando las ventas pero deja que una compra anote filas que apuntan al comercio.

## Auditoría de seguridad

En noviembre de 2026 hice una auditoría completa del código, la base y la configuración de la nube.

| | Cantidad |
|---|---|
| Hallazgos confirmados | 19 (4 graves, 8 medios, 7 leves) |
| Para confirmar | 11, revisados uno por uno después |
| Arreglados | todos los graves y medios, en 6 PRs ordenados por prioridad, cada uno con su migración verificada en producción |

**Lo que separaba bien:** un dueño de otro (RLS). **Lo que había que mejorar:** el límite entre jefe y empleado
dentro del mismo comercio. La causa común era que el navegador tenía más permisos de escritura de los que
necesitaba.

**Arreglos principales:**
- El navegador ya no escribe en la base: solo inicia sesión. La API escribe con un rol propio.
- El PIN se guarda con pimienta (un secreto que solo tiene el servidor) y el bloqueo por intentos fallidos no se
  puede saltear con pedidos simultáneos.
- Los datos cifrados quedaron atados a su fila (ver [decisiones técnicas](decisiones-tecnicas.md#1-cifrado-por-comercio)).
- Límite de tamaño de pedidos, cola de facturas repartida por comercio, sesión del jefe más corta y cierre de
  sesión que anula la llave en el servidor.

**Otras prácticas:**
- Altas solo por invitación (no hay registro abierto).
- Verificación en dos pasos en GitHub y repositorio de producción privado.
- Respaldo semanal de la base, cifrado con `age` antes de salir del servidor.
- Tabla de auditoría con quién cambió qué y cuándo.
- Una prueba de aislamiento en SQL corre en cada PR: un dueño intenta ver y modificar lo de otro, y la prueba falla si algo se filtra o si una tabla nueva le da permisos de escritura al navegador.
