"""Calificación con código de una respuesta contra la respuesta esperada (formato de mensajes_dev.jsonl).

Se usa en las pruebas, en la evaluación con MLflow y en la comparación de alternativas.
`pendientes[].texto` no se compara literalmente: es un fragmento libre del mensaje.
"""

from __future__ import annotations

import json
from collections import Counter
from pathlib import Path

CRITERIOS = ("estado", "lineas", "precios", "total", "fecha_entrega", "motivos_revision", "sustituciones",
             "pendientes")


def _lineas(r: dict) -> Counter:
    return Counter((x["sku"], int(x["cantidad"])) for x in r.get("lineas", []))


def _precios(r: dict) -> Counter:
    return Counter((x["sku"], int(x["cantidad"]), round(float(x["precio_unitario"]), 2),
                    round(float(x["descuento_pct"]), 2), round(float(x["subtotal"]), 2)) for x in r.get("lineas", []))


def _sust(r: dict) -> Counter:
    return Counter((s["sku_solicitado"], s["sku_entregado"], int(s["cantidad"])) for s in r.get("sustituciones", []))


def _pend(r: dict) -> Counter:
    return Counter((p["motivo"], tuple(sorted(p.get("opciones") or []))) for p in r.get("pendientes", []))


def calificar(respuesta: dict, esperado: dict) -> dict[str, bool]:
    """Un booleano por criterio + `perfecto` (todos correctos)."""
    r, e = respuesta, esperado
    res = {
        "estado": r.get("estado") == e["estado"],
        "lineas": _lineas(r) == _lineas(e),
        "precios": _precios(r) == _precios(e),
        "total": abs(float(r.get("total", -1)) - float(e["total"])) < 0.005,
        "fecha_entrega": r.get("fecha_entrega") == e["fecha_entrega"],
        "motivos_revision": set(r.get("motivos_revision", [])) == set(e["motivos_revision"]),
        "sustituciones": _sust(r) == _sust(e),
        "pendientes": _pend(r) == _pend(e),
    }
    res["perfecto"] = all(res.values())
    return res


def cargar_casos(*rutas: Path) -> list[dict]:
    casos = []
    for ruta in rutas:
        if not ruta.exists():
            continue
        for linea in ruta.read_text(encoding="utf-8").splitlines():
            if linea.strip():
                caso = json.loads(linea)
                caso["_origen"] = ruta.stem
                casos.append(caso)
    return casos
