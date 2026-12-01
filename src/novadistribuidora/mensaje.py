"""Mensaje de confirmación al cliente, generado con plantilla a partir del pedido YA calculado.

Por construcción es coherente con el pedido: sólo menciona líneas, sustituciones, fecha y total
calculados; nunca repite texto libre del cliente (que podría contener instrucciones o precios inventados).
"""

from __future__ import annotations

from datetime import datetime

from novadistribuidora.datos import Catalogo
from novadistribuidora.reglas import Pedido

_DIAS = ["lunes", "martes", "miércoles", "jueves", "viernes", "sábado", "domingo"]
_MESES = ["enero", "febrero", "marzo", "abril", "mayo", "junio", "julio", "agosto", "septiembre", "octubre",
          "noviembre", "diciembre"]
_PLURAL = {"fardo": "fardos", "caja": "cajas", "display": "displays", "quintal": "quintales"}
_PENDIENTES = {
    "producto_ambiguo": "hay productos que no pudimos identificar con certeza",
    "producto_no_existe": "algunos productos que pidió no los manejamos en nuestro catálogo",
    "agotado_sin_sustituto": "algunos productos están agotados por el momento",
    "cantidad_no_convertible": "algunas cantidades no corresponden a empaques completos",
}


def _saludo(recepcion: datetime) -> str:
    if recepcion.hour < 12:
        return "¡Buenos días!"
    if recepcion.hour < 19:
        return "¡Buenas tardes!"
    return "¡Buenas noches!"


def _enumerar(partes: list[str]) -> str:
    if len(partes) <= 1:
        return "".join(partes)
    return ", ".join(partes[:-1]) + " y " + partes[-1]


def _cantidad(catalogo: Catalogo, sku: str, cantidad: int) -> str:
    p = catalogo.productos[sku]
    unidad = p.unidad_venta if cantidad == 1 else _PLURAL.get(p.unidad_venta, p.unidad_venta + "s")
    return f"{cantidad} {unidad} de {p.nombre}"


def redactar(pedido: Pedido, catalogo: Catalogo, recepcion: datetime) -> str:
    saludo = _saludo(recepcion)
    if pedido.estado == "fuera_de_alcance":
        return f"{saludo} Gracias por escribirnos. Un asesor atenderá su mensaje a la brevedad."

    partes = [saludo]
    if pedido.lineas:
        lineas = _enumerar([_cantidad(catalogo, linea.sku, linea.cantidad) for linea in pedido.lineas])
        partes.append(f"Recibimos su pedido: {lineas}.")
    else:
        partes.append("Recibimos su mensaje.")
    verbo = "le enviaríamos" if pedido.estado == "requiere_revision" else "le enviamos"
    for s in pedido.sustituciones:
        partes.append(f"{catalogo.productos[s.sku_solicitado].nombre} está agotado; en su lugar {verbo} "
                      f"{catalogo.productos[s.sku_entregado].nombre}.")
    avisos = [_PENDIENTES[m] for m in dict.fromkeys(p.motivo for p in pedido.pendientes) if m in _PENDIENTES]
    if avisos:
        texto = _enumerar(avisos)
        partes.append(texto[0].upper() + texto[1:] + ".")
    if pedido.lineas:
        partes.append(f"Total: Q{pedido.total:,.2f}.")
    if pedido.estado == "requiere_revision":
        partes.append("Un asesor revisará y le confirmará su pedido antes de enviarlo.")
    if pedido.fecha_entrega and pedido.lineas:
        f = pedido.fecha_entrega
        cuando = f"el {_DIAS[f.weekday()]} {f.day} de {_MESES[f.month - 1]}"
        partes.append(f"Entrega {'prevista ' if pedido.estado == 'requiere_revision' else ''}{cuando}.")
    partes.append("¡Gracias!")
    return " ".join(partes)
