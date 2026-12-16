# Código elegido

Fragmentos **reales** del repositorio privado de Mantenete. Están copiados tal cual (con los comentarios en
español que escribo en el código) y cada archivo empieza con un encabezado que explica qué mirar.
No son ejecutables por sí solos: les faltan el resto de los módulos.

| Archivo | Tema | Qué muestra |
|---|---|---|
| [`cola_facturas_skip_locked.sql`](cola_facturas_skip_locked.sql) | PostgreSQL | Cola de trabajo con `FOR UPDATE SKIP LOCKED`, reparto justo por comercio con `row_number()` y el bug de concurrencia que encontré y arreglé |
| [`reintentos_facturas.py`](reintentos_facturas.py) | Python | Trabajador de fondo: backoff creciente, hilos por punto de venta, aislamiento de errores, mínimo privilegio |
| [`test_dos_servidores.py`](test_dos_servidores.py) | Pruebas | Dos trabajadores a la vez contra un ARCA falso: ni números repetidos ni salteados |
| [`sobres_cifrados.py`](sobres_cifrados.py) | Criptografía | AES-256-GCM con AAD por fila, HKDF, versionado del formato sin migración masiva |
| [`rls_solo_mis_comercios.sql`](rls_solo_mis_comercios.sql) | Seguridad | Row Level Security multi-dueño y la lección de la auditoría sobre los GRANT |
| [`ventas_sin_conexion.ts`](ventas_sin_conexion.ts) | Frontend | IndexedDB + Web Crypto con llave no extraíble, sincronización idempotente |
