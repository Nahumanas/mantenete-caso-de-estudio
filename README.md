# Mantenete · caso de estudio

> **¿Se te escapó un número de nuevo?** Mantenete es un sistema de caja, stock y finanzas para comercios de barrio
> (kiosco, ferretería, tienda de ropa, gimnasio), pensado para un dueño que tiene más de un local.

Este repositorio es la **vitrina** del proyecto: explica qué hice, cómo lo armé y por qué tomé cada decisión.
El código de producción está en un repositorio privado porque el sistema maneja datos reales de comercios.
Acá vas a encontrar la arquitectura, las decisiones técnicas, capturas y **fragmentos de código reales** elegidos.

**[Probar la demo](https://mantenete-app.vercel.app/ingresar?demo)**: elegí un comercio, entrá como **Jefe** con el PIN **`1234`**.
La demo usa datos de prueba que se guardan en tu navegador (no toca la base real).

![Una venta en la caja: escanear, promo automática, vuelto y cobrar](capturas/venta-en-caja.gif)

---

## El problema

En un comercio de barrio la plata se controla con un cuaderno, una planilla de Excel o de memoria. Los problemas
se repiten: el efectivo no cierra al final del día y nadie sabe por qué, el stock real no coincide con el anotado,
los vencimientos se descubren tarde y el dueño con dos o tres locales no sabe cómo viene cada uno sin ir en persona.

Los sistemas de gestión que existen suelen ser caros, complicados o pensados para cadenas grandes.

## La solución

Una aplicación web que se usa desde la compu del mostrador, una tablet o el celular:

| Para el que atiende | Para el dueño |
|---|---|
| Caja con lector de códigos de barras, promos automáticas y vuelto | Tablero con todos sus comercios juntos |
| Apertura, cierre con arqueo y **relevo de turno** (queda anotado quién tenía la caja si faltó plata) | Reportes por mes, semana o fechas, con ganancia bruta y neta, y Excel descargable |
| Sigue cobrando **sin internet** y sincroniza solo cuando vuelve | Permisos por empleado: cada uno ve solo lo que el dueño le habilita |
| Ingreso por DNI en el gimnasio (verde, amarillo o rojo) | **Factura electrónica de ARCA** automática al cobrar, con reintentos y avisos por Telegram |
| Cobro con QR de Mercado Pago | Copia de todos sus datos en Excel cuando quiera |

| Inicio del dueño: todos los comercios | Reportes del mes |
|---|---|
| ![Inicio](capturas/inicio.png) | ![Reportes](capturas/reportes.png) |
| **Factura ARCA: qué pasa si ARCA se cae** | **Gimnasio: clases de la semana** |
| ![Facturas](capturas/facturas-arca-simulada.png) | ![Clases](capturas/gimnasio-clases.png) |

<p align="center"><img src="capturas/celular-panel-del-dia.png" alt="Panel del día en el celular" width="300"></p>

## Stack

| Capa | Tecnología | Por qué |
|---|---|---|
| Frontend | **Next.js + React + TypeScript**, Tailwind, Zustand | Una sola base de código para compu, tablet y celular. Se publica en Vercel |
| API | **FastAPI (Python)** con psycopg 3 | Toda la lógica de negocio, el cifrado y la factura en un lugar que el usuario no puede tocar |
| Base de datos | **PostgreSQL en Supabase** con Row Level Security | Login listo, RLS para separar a cada dueño, copias de seguridad |
| Trabajo de fondo | Hilo trabajador dentro de la API + cola en PostgreSQL (`FOR UPDATE SKIP LOCKED`) | Sin sumar Redis ni otro servicio pago |
| Sin conexión | IndexedDB + Web Crypto (AES-GCM) + Service Worker | La caja no se puede frenar porque se cortó internet |
| CI/CD | GitHub Actions | Pruebas en cada PR, migraciones automáticas al mergear, respaldo semanal cifrado |
| Avisos | Telegram Bot API, Brevo (mail) | El dueño se entera sin abrir el sistema |
| Integraciones | ARCA (WSFE, factura electrónica), Mercado Pago (QR) | Lo que un comercio argentino necesita de verdad |

El proyecto empezó como un prototipo en **Python + Streamlit** para validar la idea con datos de prueba. Cuando
hizo falta que lo usaran varias personas a la vez, con login y celular, lo migré a Next.js + FastAPI.

## Números del proyecto

| | |
|---|---|
| Pull requests mergeados | **103** |
| Migraciones de base de datos | **31**, aplicadas solas por CI al mergear |
| Pruebas automáticas | **~500**: 268 de la API (pytest contra PostgreSQL real), 231 de la lógica del frontend (Vitest) y pruebas en un Chrome real (Playwright) |
| Líneas de código | ~23.000 TypeScript, ~4.000 Python en la API, ~4.000 SQL |
| Auditoría de seguridad | 19 hallazgos confirmados, todos los graves y medios arreglados en 6 PRs |

## Qué hay en este repositorio

| Documento | Qué cuenta |
|---|---|
| [Arquitectura](docs/arquitectura.md) | El diagrama, cómo viaja una venta y por qué elegí cada pieza |
| [Decisiones técnicas](docs/decisiones-tecnicas.md) | Cifrado por comercio, factura ARCA con cola y reintentos, modo sin conexión, permisos |
| [Calidad: pruebas, carga y seguridad](docs/calidad.md) | Cómo pruebo, qué encontró la prueba de carga y qué arreglé después de la auditoría |
| [Código elegido](codigo/) | Fragmentos reales del repositorio privado, con la explicación de cada uno |

## Lo que aprendí

- **RLS no alcanza solo.** Las políticas separaban bien a un dueño de otro, pero los permisos amplios del rol
  del navegador dejaban que un empleado con la sesión abierta escribiera donde no debía. La solución fue que
  el navegador no escriba nada en la base: todo pasa por la API, que tiene su propio rol.
- **Una cola en PostgreSQL tiene trampas.** Con `SKIP LOCKED`, si el filtro no se repite en el paso que traba
  la fila, dos servidores pueden tomar la misma tarea. Lo encontró una prueba que a veces fallaba.
- **La latencia se mide, no se supone.** Una venta hacía 15 viajes a la base. Con la base en otra región, eso
  daba casi 2 segundos. Agrupando consultas bajó a 2 viajes y unos 250 ms.
- **Con plata de por medio, cada caso raro importa.** Una factura que ARCA autorizó pero cuya respuesta se
  perdió no se puede reintentar a ciegas: primero hay que preguntar si ya existe.

## Sobre este proyecto

Lo hice yo, como proyecto propio mientras estudio Ciencia de Datos en Teclab. Usé asistentes de IA para
programar (Claude Code) como compañero de trabajo: las decisiones de producto y de arquitectura, la revisión
de cada cambio y las pruebas en producción (factura real en el entorno de prueba de ARCA, cobro real con
Mercado Pago) las hice yo.

El código de producción es privado. Si sos reclutador o reclutadora y querés revisarlo, escribime y te doy
acceso de lectura por un tiempo.

**Contacto:** [LinkedIn](https://www.linkedin.com/in/nahuel-lautaro-mansilla-astudillo-818857375/) · [GitHub @Nahumanas](https://github.com/Nahumanas)

---

<sub>Todos los derechos reservados. Los fragmentos de código se muestran solo como ejemplo de trabajo.</sub>
