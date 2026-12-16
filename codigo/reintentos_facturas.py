# =============================================================================
# Fragmento de: servidor/app/trabajador.py
# (repositorio privado de Mantenete; se muestran el encabezado, la espera entre intentos y el envío)
#
# Lo que muestra:
#   · Backoff con espera creciente (1, 2, 5, 10, 30 min) y un techo para fallas permanentes.
#   · Concurrencia acotada: un hilo por punto de venta, hasta LUGARES a la vez, y en orden dentro de cada uno.
#   · Un error inesperado en una factura no frena a las demás: se anota y se reprograma.
#   · El trabajador no usa la sesión de ningún usuario: tiene un rol propio de la base que solo puede
#     ejecutar las funciones de la cola (no lee ventas ni nada cifrado). Mínimo privilegio.
# =============================================================================

"""El trabajador de fondo: manda a ARCA las facturas pendientes sin que nadie espere (factura ARCA, etapa 2).

Cómo funciona:
  · Corre en un hilo aparte dentro de la API (lo prende main.py al arrancar). Cada ESPERA_SIN_TRABAJO segundos, o
    apenas una venta deja su factura pendiente (despertar()), toma las facturas a las que les toca salir.
  · Las toma con privado.trabajador_tomar: cada una queda "reservada" 3 minutos, así dos servidores prendidos a la
    vez (pasa en cada deploy de Render) nunca toman la misma. Además siguen el turno por punto de venta y el
    "enviando" de la etapa 1 (facturacion.py): aunque dos la mandaran, ARCA no la factura dos veces.
  · Manda de a una por punto de venta (en orden, así los números siguen el orden de las ventas) y hasta LUGARES
    puntos de venta a la vez (un comercio con ARCA lento no frena a los demás).
  · Si ARCA no contesta o da un error, la reintenta a los 1, 2, 5, 10 y 30 minutos, y después cada 30. Después de
    INTENTOS_LARGOS intentos (unas 9 horas), cada 2 horas: una factura que falla siempre no ocupa la cola.
  · Toma hasta 4 facturas por comercio en cada vuelta (privado.trabajador_tomar): un comercio con mucha cola no
    deja esperando a los demás.
  · Si ARCA la rechaza, o va AVISAR_DESPUES_DE intentos sin salir, le avisa al jefe por Telegram (una sola vez).
  · A las 22 h (hora argentina) hace el control del día (controlar).

No usa la sesión de nadie: usa el rol mantenete_trabajador de la base (base.como_trabajador), que solo puede
ejecutar las funciones privado.trabajador_* (no lee ventas, productos ni nada cifrado).

Render gratis se duerme a los 15 minutos sin pedidos, y el trabajador se duerme con él: lo que quedó pendiente sale
cuando el servidor se despierta (ARCA acepta la factura hasta 5 días después; 10 en servicios). A las 22 h lo
despierta el workflow "Control de facturas" de GitHub (.github/workflows/control-facturas.yml).
"""

import threading
from collections import defaultdict
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime, timedelta

from fastapi import HTTPException

from . import arca, config, facturacion, telegram
from .avisos import plata
from .base import como_trabajador
from .formato import ARGENTINA
from .telegram import texto

ESPERAS_MINUTOS = (1, 2, 5, 10, 30)  # después de cada intento fallido (el último se repite)
INTENTOS_LARGOS = 20  # desde acá, cada ESPERA_LARGA_MINUTOS
ESPERA_LARGA_MINUTOS = 120
AVISAR_DESPUES_DE = 5  # intentos sin salir
TANDA = 20  # cuántas toma por vuelta
LUGARES = 4  # cuántos puntos de venta manda a la vez
ESPERA_SIN_TRABAJO = 20  # segundos entre vueltas si nadie lo despierta
OTRA_SALIENDO = timedelta(seconds=30)  # si otra factura del punto de venta está saliendo, vuelve a probar en esto
HORA_CONTROL = 22  # hora argentina
DIAS_DEL_CONTROL = 10  # el control mira las facturas de estos últimos días

TRABAJADOR = facturacion.TRABAJADOR


def espera(intentos: int) -> timedelta:
    """Cuánto esperar para el próximo intento, según cuántos van."""
    if intentos >= INTENTOS_LARGOS:
        return timedelta(minutes=ESPERA_LARGA_MINUTOS)
    return timedelta(minutes=ESPERAS_MINUTOS[min(max(intentos, 1), len(ESPERAS_MINUTOS)) - 1])


def _ahora() -> datetime:
    return datetime.now(UTC)


# ---------------------------------------------------------------- mandar

def una_vuelta(limite: int = TANDA) -> int:
    """Manda las facturas a las que les toca. Devuelve cuántas tomó."""
    # Sin ningún certificado no hay nada que hacer. Si falta el de un solo ambiente, sus facturas igual se toman:
    # quedan pendientes con el motivo a la vista (y el aviso al jefe), en vez de esperar calladas.
    if not any(arca.certificado_listo(a) for a in arca.AMBIENTES):
        return 0
    with como_trabajador() as con:
        tomadas = con.execute("select * from privado.trabajador_tomar(%s)", (limite,)).fetchall()
    if not tomadas:
        return 0
    por_turno: dict[str, list[dict]] = defaultdict(list)
    for f in tomadas:
        por_turno[facturacion.clave_turno(f)].append(f)
    with ThreadPoolExecutor(max_workers=min(LUGARES, len(por_turno)), thread_name_prefix="factura") as hilos:
        list(hilos.map(lambda fila: [_mandar_sin_cortar(f) for f in fila], por_turno.values()))
    return len(tomadas)


def mandar(f: dict) -> dict | None:
    """Manda una factura ya tomada y deja anotado cuándo reintentarla (si hace falta) y el aviso al jefe."""
    try:
        quedo = facturacion.emitir(TRABAJADOR, f)
    except HTTPException as error:
        if error.status_code == 404:  # ya no existe (se anuló la venta) o la cuenta ya no puede facturar
            return None
        # 409: otra factura de ese punto de venta está saliendo (desde la pantalla u otro servidor)
        _reprogramar(f["id"], _ahora() + OTRA_SALIENDO)
        return None
    except Exception as error:  # noqa: BLE001 (la base o algo inesperado: se anota y se reintenta más tarde)
        print(f"Trabajador, factura {f['id']}: {type(error).__name__}: {error}", flush=True)
        _reprogramar(f["id"], _ahora() + espera(f["intentos"] + 1))
        return None

    cambios: dict = {}
    if quedo["estado"] in ("pendiente", "enviando"):
        cambios["proximo_intento"] = _ahora() + espera(quedo["intentos"])
        if quedo["intentos"] >= AVISAR_DESPUES_DE and quedo["avisada"] is None:
            _avisar(quedo)
            cambios["avisada"] = _ahora()
    elif quedo["estado"] == "rechazada" and quedo["avisada"] is None:
        _avisar(quedo)
        cambios["avisada"] = _ahora()
    return facturacion.guardar(TRABAJADOR, quedo["id"], **cambios) if cambios else quedo
# ... (sigue: avisos por Telegram, control de las 22 h, arrancar y parar el hilo)
