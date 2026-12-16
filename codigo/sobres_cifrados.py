# =============================================================================
# Fragmento de: servidor/app/sobres.py
# (repositorio privado de Mantenete; se muestran el encabezado, la derivación de claves y cerrar/abrir)
#
# Lo que muestra:
#   · AES-256-GCM con nonce al azar por sobre.
#   · HKDF para sacar dos claves independientes de la clave del comercio: una cifra, la otra hace huellas.
#   · AAD (datos asociados) "tabla|comercio|fila": el sobre queda atado a su lugar. Copiado a otra fila,
#     a otra tabla o a otro comercio, no abre (InvalidTag).
#   · Versionado del formato (v1 → v2) sin migración masiva: los viejos se leen y pasan a v2 al modificarse.
# =============================================================================

"""Los datos cifrados de cada fila (paso 5, etapa 5, parte 3).

Cada fila guarda sus datos del negocio en una sola columna "sobre": un JSON cifrado con la clave de su
comercio (AES-256-GCM). La base nunca ve los números, los nombres de los productos ni los datos de los socios.

    sobre = "v2:<fila>:" + base64(nonce + cifrado)
        <fila> es un número al azar (uuid) que identifica a la fila para siempre. El contexto del cifrado
        ("tabla|comercio|fila") queda pegado al cifrado: un sobre copiado a otra tabla, a otro comercio o con
        otro número de fila no abre. Y la base (migración 20261205000000) no deja:
          - dos filas de una tabla con el mismo número (copiar un sobre a otra fila = número repetido),
          - cambiarle el número a una fila (cambiar sobres entre dos filas),
          - escribir un sobre "v1" nuevo.
        Así, pasar el sobre de una venta chica a una grande (o el arqueo de otro día) ya no queda en silencio
        (hallazgo medio 12 de la auditoría).
    sobre = "v1:" + base64(nonce + cifrado)       los de antes: atados solo a "tabla|comercio". Se siguen
                                                  leyendo, pero no se pueden mover (la base no acepta escribir
                                                  un v1) y cada vez que una fila se modifica pasa a v2 sola.

Para lo que hay que buscar o no repetir (el código de un producto, el DNI de un socio) se guarda además una
"huella": un HMAC con la clave del comercio. Igual valor da igual huella, pero no se puede dar vuelta.

Cada pedido arma un Cofre con la llave de sesión: el jefe abre todos sus comercios (con la clave del dueño),
el empleado solo el suyo (con la clave que abrió el código de empleados).
"""

import hashlib
import hmac
import json
import secrets
import uuid
from decimal import ROUND_HALF_UP, Decimal
from typing import Any

from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from cryptography.hazmat.primitives.kdf.hkdf import HKDF
from fastapi import HTTPException
from psycopg import Connection

from .cifrado import LARGO_CLAVE, LARGO_NONCE, VERSION, ClaveIncorrecta, Llave, b64, de_b64

TEXTO, NUMERO, JSON = "texto", "numero", "json"
VERSION_FILA = "v2"  # los sobres atados a su fila (ver arriba)

# Lo que va adentro del sobre de cada tabla (y de qué tipo). Lo demás de la fila queda a la vista.
CAMPOS: dict[str, dict[str, str]] = {
    "productos": {"codigo": TEXTO, "nombre": TEXTO, "categoria": TEXTO, "precio_venta": NUMERO, "costo": NUMERO},
    # diferencias: en las ventas sin conexión, los productos que se cobraron a otro precio que el de ahora
    "ventas": {"subtotal": NUMERO, "descuento": NUMERO, "total": NUMERO, "promos": JSON, "diferencias": JSON},
    "ventas_detalle": {"nombre": TEXTO, "categoria": TEXTO, "precio_unitario": NUMERO, "costo_unitario": NUMERO},
    # ... (otras 18 tablas)
}



def _derivar(clave: bytes, para: str) -> bytes:
    return HKDF(algorithm=hashes.SHA256(), length=LARGO_CLAVE, salt=None, info=f"mantenete/{para}/v1".encode()).derive(clave)


def _numero(valor: Any) -> str | None:
    if valor is None:
        return None
    return str(Decimal(str(valor)).quantize(CENTAVOS, rounding=ROUND_HALF_UP))


class _Comercio:
    """Las dos claves que salen de la clave de un comercio: una para los sobres y otra para las huellas."""

    def __init__(self, clave: bytes):
        self.sobres = AESGCM(_derivar(clave, "sobres"))
        self.huellas = _derivar(clave, "huellas")



class Cofre:
    """Abre y cierra los sobres de un pedido. Se arma con la conexión (ya como el usuario) y su llave de sesión."""

    # ... (abrir la clave de cada comercio con la llave de sesión del jefe o del empleado)

    @staticmethod
    def _contexto(tabla: str, comercio_id: int, fila: str | None = None) -> bytes:
        if fila is None:  # los sobres v1, de antes
            return f"mantenete/sobre/v1|{tabla}|comercio={comercio_id}".encode()
        return f"mantenete/sobre/v2|{tabla}|comercio={comercio_id}|fila={fila}".encode()

    def cerrar(self, tabla: str, comercio_id: int, valores: dict, fila_id: int | None = None) -> str:
        """El sobre de una fila. Hay que pasar TODOS los campos de la tabla (así ninguno se pierde sin querer).
        fila_id: al MODIFICAR una fila que ya se abrió, su id, así el sobre nuevo conserva su número de fila
        (la base no deja cambiarlo). Para una fila nueva, nada: se elige un número nuevo al azar."""
        campos = CAMPOS[tabla]
        if set(valores) != set(campos):
            raise ValueError(f"El sobre de {tabla} lleva {sorted(campos)}, no {sorted(valores)}")
        datos = {k: _numero(v) if campos[k] == NUMERO else v for k, v in valores.items()}
        texto = json.dumps(datos, ensure_ascii=False, separators=(",", ":")).encode()
        fila = self._filas.get((tabla, fila_id)) if fila_id is not None else None
        fila = fila or str(uuid.uuid4())
        nonce = secrets.token_bytes(LARGO_NONCE)
        cifrado = self._comercio(comercio_id).sobres.encrypt(nonce, texto, self._contexto(tabla, comercio_id, fila))
        return f"{VERSION_FILA}:{fila}:{b64(nonce + cifrado)}"

    def abrir(self, tabla: str, fila: dict | None) -> dict | None:
        """La fila con sus datos a la vista (como era antes del cifrado). Sin el sobre ni las huellas."""
        if fila is None:
            return None
        fila = dict(fila)
        sobre = fila.pop("sobre")
        for h in HUELLAS:
            fila.pop(h, None)
        comercio_id = fila["comercio_id"]
        try:
            version, resto = sobre.split(":", 1)
            if version == VERSION_FILA:
                numero, cuerpo = resto.split(":", 1)
                numero = str(uuid.UUID(numero))
            elif version == VERSION:
                numero, cuerpo = None, resto
            else:
                raise ValueError(version)
            crudo = de_b64(cuerpo)
            texto = self._comercio(comercio_id).sobres.decrypt(
                crudo[:LARGO_NONCE], crudo[LARGO_NONCE:], self._contexto(tabla, comercio_id, numero)
            )
        except (InvalidTag, ValueError) as error:
            raise HTTPException(409, "Hay un dato que no se puede abrir (¿lo tocaron en la base?). Avisale a Nahuel.") from error
        if numero is not None and fila.get("id") is not None:
            self._filas[(tabla, fila["id"])] = numero
        campos = CAMPOS[tabla]
        for k, v in json.loads(texto).items():
            fila[k] = Decimal(v) if campos.get(k) == NUMERO and v is not None else v
        # Los sobres de antes de agregar un campo no lo tienen (por ejemplo "diferencias" en las ventas)
        for k, tipo in campos.items():
            fila.setdefault(k, [] if tipo == JSON else None)
        return fila

    def recordar(self, tabla: str, fila: dict) -> None:
        """Anota el número de fila de un sobre sin abrirlo (cuando solo se va a pisar con uno nuevo)."""
        sobre = fila.get("sobre") or ""
        if sobre.startswith(VERSION_FILA + ":") and fila.get("id") is not None:
            self._filas[(tabla, fila["id"])] = sobre.split(":", 2)[1]
