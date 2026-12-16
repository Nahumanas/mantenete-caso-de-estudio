# =============================================================================
# Fragmento de: servidor/pruebas/test_facturas_al_cobrar.py
# (repositorio privado de Mantenete; una de las 268 pruebas de la API)
#
# Corre contra un PostgreSQL real y un ARCA falso (el fixture "afip"), que puede tardar, cortar la respuesta
# o rechazar. Simula un deploy: dos servidores con dos trabajadores tomando de la misma cola a la vez.
#
# Qué comprueba:
#   · 20 ventas → 20 facturas numeradas del 1 al 20, sin repetir ni saltear.
#   · ARCA recibió exactamente 20 pedidos de autorización: ninguna factura se mandó dos veces.
#
# Esta prueba era la que fallaba "a veces" y llevó a encontrar el bug de SKIP LOCKED
# (ver cola_facturas_skip_locked.sql). Después del arreglo se subió de 10 a 40 vueltas.
# =============================================================================

def test_dos_servidores_a_la_vez_no_repiten_ni_saltean_numeros(cliente, afip, monkeypatch):
    """En cada deploy de Render hay un rato dos servidores prendidos: dos trabajadores. Cada uno tiene SUS turnos en
    memoria (no se ven entre sí): lo que los separa es la base (la reserva con "skip locked" y una sola "enviando"
    por punto de venta) y la pregunta a ARCA antes de reintentar."""
    afip.demora = 0.01
    ana, cid, producto, pv = _kiosco_al_cobrar(cliente, "ana.dos.servidores@gmail.com")
    ids = [_vender(cliente, ana, cid, producto, cantidad=1)["factura"]["id"] for _ in range(20)]
    turnos = threading.local()

    def turno_de_este_servidor(clave):
        if not hasattr(turnos, "d"):
            turnos.d = {}
        return turnos.d.setdefault(clave, threading.Lock())

    monkeypatch.setattr(facturacion, "_turno", turno_de_este_servidor)
    monkeypatch.setattr(trabajador, "LUGARES", 1)  # cada servidor, de a una (así cada uno usa su propio turno)
    # Cada vuelta toma hasta 4 por comercio ENTRE LOS DOS servidores, y cuando chocan en el mismo punto de venta
    # uno espera: salen unas 2 por vuelta. Lo que se prueba es que no se repitan ni salteen números, no la
    # velocidad: se dan vueltas de sobra (termina apenas salen todas).
    for _ in range(40):
        a_la_vez([trabajador.una_vuelta, trabajador.una_vuelta])
        if _sql(f"select count(*) from public.facturas where id = any(array{ids}) and estado <> 'autorizada'") == "0":
            break
        _ya_le_toca()
    numeros = sorted(int(n) for n in _sql(f"select string_agg(numero::text, ',') from public.facturas where id = any(array{ids})").split(","))
    assert numeros == list(range(1, 21))
    assert [m for m, _ in afip.pedidos].count("FECAESolicitar") == 20  # ARCA no recibió ninguna dos veces
    assert sorted(n for (p, t, n) in afip.comprobantes if p == pv) == list(range(1, 21))


