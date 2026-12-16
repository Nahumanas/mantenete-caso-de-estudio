# Arquitectura

```mermaid
flowchart LR
    subgraph Navegador["Navegador (compu del mostrador, tablet o celular)"]
        UI["Next.js + React<br/>Zustand"]
        IDB[("IndexedDB<br/>ventas sin conexión<br/>cifradas con AES-GCM")]
        SW["Service Worker<br/>abre la caja sin internet"]
    end

    subgraph Vercel
        Front["Frontend estático<br/>y páginas del servidor"]
    end

    subgraph Render
        API["API FastAPI<br/>reglas de negocio, permisos,<br/>cifrado por comercio"]
        Trab["Trabajador de fondo<br/>cola de facturas"]
    end

    subgraph Supabase
        Auth["Login con Gmail<br/>(solo invitados)"]
        DB[("PostgreSQL<br/>RLS + datos cifrados")]
    end

    subgraph Externos["Servicios externos"]
        ARCA["ARCA<br/>factura electrónica"]
        MP["Mercado Pago<br/>QR"]
        TG["Telegram<br/>avisos al dueño"]
    end

    GH["GitHub Actions<br/>pruebas, migraciones,<br/>respaldo semanal cifrado"]

    UI --> Front
    UI <-->|"guarda y sincroniza"| IDB
    SW -.-> UI
    UI -->|"solo login"| Auth
    UI -->|"todo lo demás, con token + llave de sesión"| API
    API --> DB
    Trab --> DB
    Trab --> ARCA
    API --> MP
    API --> TG
    Trab --> TG
    GH -->|"migraciones al mergear"| DB
    GH -->|"control nocturno"| API
```

## Cómo viaja una venta

1. El empleado escanea los productos en la **Caja**. Las promos (2x1, % por medio de pago, % por categoría)
   se calculan en el navegador para mostrar el total al instante.
2. Al cobrar, la página manda la venta a la **API** con el token de Supabase y una **llave de sesión** que abre
   los datos cifrados de ese comercio.
3. La API **vuelve a calcular** las promos con los precios de la base. Si el descuento no coincide con lo que mandó
   la compu, la venta se guarda igual (la plata ya se cobró) pero queda marcada **"para revisar"** para el dueño.
4. En **una sola transacción** guarda la venta, sus renglones cifrados, la resta de stock y, si el comercio
   factura al cobrar, la factura pendiente. Todo o nada.
5. El **trabajador de fondo** toma la factura de la cola y la manda a ARCA. Si ARCA no contesta, reintenta solo.
6. Si no hay internet, la venta queda cifrada en **IndexedDB** y se manda sola cuando vuelve la conexión, sin
   duplicarse (cada venta lleva un identificador único generado en la compu).

## Por qué cada pieza

**Next.js en Vercel.** El sistema se usa en el mostrador, en una tablet y en el celular del dueño. Una sola
aplicación web responsive evita mantener tres. Vercel publica cada PR en una dirección de vista previa, lo que
me deja probar en el celular antes de mergear.

**FastAPI como capa intermedia, aunque Supabase permite hablar directo con la base.** Lo probé al principio y
encontré dos problemas: los datos del negocio van cifrados y la clave no puede estar en el navegador, y las
reglas de permisos (qué puede hacer un empleado y qué solo el jefe) son más fáciles de escribir y probar en
Python que en políticas SQL. Hoy el navegador solo usa Supabase para iniciar sesión.

**PostgreSQL con RLS de todos modos.** Aunque la API controla los permisos, la base tiene una segunda barrera:
cada fila pertenece a un comercio, y la política `solo mis comercios` hace que una consulta solo vea los del
dueño conectado. Si un día la API tiene un error, la base no deja mezclar datos de dos dueños.
Ver [el fragmento de RLS](../codigo/rls_solo_mis_comercios.sql).

**La cola de facturas dentro de PostgreSQL, sin Redis.** Con el volumen de un comercio de barrio, PostgreSQL
alcanza y sobra. `FOR UPDATE SKIP LOCKED` permite que dos servidores (pasa en cada deploy) tomen facturas
distintas sin pisarse. Un servicio menos para pagar y mantener.
Ver [el fragmento de la cola](../codigo/cola_facturas_skip_locked.sql).

**Migraciones versionadas aplicadas por CI.** Nadie pega SQL a mano en producción. Cada cambio de base es un
archivo con fecha en el repositorio, pasa por las pruebas en un PostgreSQL limpio y se aplica solo al mergear.

**GitHub Actions para todo lo automático.** Pruebas en cada PR (frontend, API contra PostgreSQL real, migraciones
desde cero), migraciones al mergear, respaldo semanal de la base cifrado con `age` y el control nocturno de facturas.
