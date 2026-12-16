# Decisiones técnicas

Cada sección cuenta el problema, qué opciones había y por qué elegí la que elegí.

## 1. Cifrado por comercio

**Problema.** Las ventas, los costos y los datos de los socios del gimnasio son información sensible del negocio.
Quería que, aun con una copia completa de la base, no se pudieran leer.

**Lo que hice.** Cada comercio tiene su propia clave al azar de 256 bits. Los datos del negocio de cada fila van
en una columna `sobre`: un JSON cifrado con **AES-256-GCM**. La base nunca ve montos, nombres de productos ni DNI.

```
PIN del jefe ──────────> Argon2id ──┐
Frase de recuperación ──> Argon2id ──┴── abren ──> CLAVE DEL DUEÑO
                                                        │ abre
Código de empleados ────> Argon2id ── abre ─────> CLAVE DE CADA COMERCIO
```

- En la base solo se guardan las claves **envueltas** (cifradas). Cambiar el PIN no obliga a volver a cifrar
  los datos: solo se vuelve a envolver la clave.
- Para buscar sin descifrar (un código de barras, un DNI repetido) se guarda una **huella HMAC** con la clave del
  comercio: mismo valor, misma huella, pero no se puede dar vuelta.
- Cada sobre está **atado a su fila** con datos asociados (AAD: `tabla|comercio|fila`). Un sobre copiado de una
  venta chica a una grande, o de un comercio a otro, no abre. Esto salió de la auditoría de seguridad: la
  primera versión ataba el sobre a la tabla y al comercio, pero no a la fila.

**Lo que cuesta.** No se puede hacer `SUM(total)` en SQL: los reportes se calculan en la API después de abrir los
sobres. Para el volumen de un comercio de barrio no es un problema, pero lo medí en la prueba de carga: descifrar
500 productos es lo más lento de la pantalla de Stock.

Ver [el fragmento de los sobres](../codigo/sobres_cifrados.py).

## 2. Factura electrónica de ARCA con cola y reintentos

**Problema.** ARCA (ex AFIP) se cae, tarda o corta la respuesta. El que cobra no puede quedarse esperando, y una
factura no se puede emitir dos veces ni saltear un número.

**Lo que hice.**
- Al cobrar, la factura queda **pendiente** en la misma transacción que la venta. Un trabajador de fondo la manda.
- La cola vive en PostgreSQL. `privado.trabajador_tomar` reserva cada factura por 3 minutos con
  `FOR UPDATE SKIP LOCKED`: dos servidores nunca toman la misma.
- **Reintentos con espera creciente**: 1, 2, 5, 10 y 30 minutos; después de unas 9 horas, cada 2 horas, para que
  una factura que falla siempre no ocupe la cola.
- **Antes de reintentar, pregunta a ARCA cuál fue el último número autorizado.** Si la respuesta anterior se
  perdió en el camino pero ARCA sí la autorizó, la recupera en vez de emitirla de nuevo.
- Un solo envío a la vez **por punto de venta**, para que los números sigan el orden de las ventas.
- Hasta 4 facturas por comercio en cada vuelta: un comercio con mucha cola no deja esperando a los demás.
- A los 5 intentos sin salir, o si ARCA la rechaza, avisa al dueño por **Telegram** (una sola vez).
- Todas las noches a las 22 h, un **control** revisa lo que quedó sin salir y que la numeración coincida con ARCA.

**Por qué no "ACID y listo".** La transacción de PostgreSQL protege la base, pero ARCA está afuera: no hay
transacción que abarque los dos. Por eso existe el estado `enviando` y la consulta previa antes de reintentar.

En la demo pública hay una **simulación completa** (sin conectarse a ARCA) con botones para tirar ARCA, cortar
la respuesta o rechazar una factura, y ver qué hace el sistema solo.

Ver [la cola](../codigo/cola_facturas_skip_locked.sql), [los reintentos](../codigo/reintentos_facturas.py)
y [la prueba con dos servidores](../codigo/test_dos_servidores.py).

## 3. Modo sin conexión

**Problema.** En un kiosco, internet se corta. Si la caja no cobra, el sistema no sirve.

**Lo que hice.**
- Un Service Worker guarda la aplicación para que abra sin internet.
- Una "foto" de los productos y precios queda en **IndexedDB**, cifrada con una llave AES-GCM que crea el
  navegador como **no extraíble**: la página la puede usar, pero nadie la puede copiar como texto.
- Las ventas cobradas sin internet van a una **cola local**. Cuando vuelve la conexión se mandan solas, en tandas.
- Cada venta lleva un **`idCliente`** (UUID generado en la compu). La base tiene un índice único por comercio y
  `idCliente`: si la misma venta llega dos veces (internet que parpadea), la segunda devuelve la primera.
  Es **idempotencia**: mandar dos veces es igual que mandar una.
- Si dos pestañas intentan sincronizar a la vez, `navigator.locks` deja pasar a una sola.
- Al cerrar sesión **nunca** se borra la cola: serían ventas cobradas.

**Decisión de negocio.** Si la última unidad de un producto se vende en dos compus sin conexión, el stock queda
en -1. No frené la venta: el cliente ya pagó y se llevó el producto. El negativo le avisa al dueño que algo no cerró.

Ver [el fragmento del modo sin conexión](../codigo/ventas_sin_conexion.ts).

## 4. Permisos: jefe y empleados

**Problema.** El dueño quiere que el empleado cobre, pero no que vea cuánto gana ni que cambie precios.

**Lo que hice.**
- El jefe entra con su **PIN**; el empleado, con su nombre (de la lista que cargó el jefe) y el **código de
  empleados** del comercio. El PIN se guarda como huella (PBKDF2 con sal y una pimienta que solo está en el
  servidor) y se traba después de varios intentos.
- El jefe elige, por empleado, qué secciones ve (Stock, Compras, Panel del día…).
- La API controla cada permiso: no alcanza con esconder el botón en la pantalla.
- Una caja cerrada no se modifica: se corrige con un **ajuste** que queda anotado con fecha, quién y por qué.

## 5. Datos del cliente: importar y exportar

- **Importar** productos y socios desde el Excel que el comercio ya tiene, aunque esté desordenado: se detectan
  las columnas por nombre, se aceptan DNI con o sin puntos, y se muestra una vista previa antes de guardar.
- **Descargar mis datos**: el dueño baja todo lo suyo en un Excel con una hoja por tema. Los datos son del
  cliente, no del sistema.
