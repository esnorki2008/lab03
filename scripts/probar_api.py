"""Envía casos (dev + propios) a la API levantada y mide exactitud y latencia de punta a punta (HTTP).

    python scripts/probar_api.py [--api http://localhost:8000] [--limite 40] [--concurrencia 4]
"""

from __future__ import annotations

import argparse
import json
import statistics
import sys
import time
import urllib.error
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

RAIZ = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(RAIZ / "src"))

from novadistribuidora.calificacion import calificar, cargar_casos  # noqa: E402

CAMPOS = {"cliente_id", "estado", "lineas", "total", "fecha_entrega", "sustituciones", "pendientes",
          "motivos_revision", "mensaje_cliente"}


def enviar(url: str, cuerpo: dict) -> tuple[int, dict, float]:
    req = urllib.request.Request(url, data=json.dumps(cuerpo, ensure_ascii=False).encode("utf-8"),
                                 headers={"Content-Type": "application/json"})
    inicio = time.perf_counter()
    try:
        with urllib.request.urlopen(req, timeout=90) as r:
            codigo, datos = r.status, r.read()
    except urllib.error.HTTPError as e:
        codigo, datos = e.code, e.read()
    return codigo, json.loads(datos or b"{}"), (time.perf_counter() - inicio) * 1000


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--api", default="http://localhost:8000")
    ap.add_argument("--limite", type=int, default=40)
    ap.add_argument("--concurrencia", type=int, default=4)
    ap.add_argument("--salida", type=Path, default=RAIZ / "evidencia" / "api_punta_a_punta.json")
    a = ap.parse_args()
    casos = cargar_casos(RAIZ / "raw_data/ejemplos/mensajes_dev.jsonl", RAIZ / "evaluacion/casos_propios.jsonl")
    casos = casos[:: max(1, len(casos) // a.limite)][: a.limite]  # muestra repartida entre ambos archivos
    url = a.api.rstrip("/") + "/v1/pedidos/interpretar"

    def correr(caso):
        codigo, r, ms = enviar(url, caso["entrada"])
        ok_contrato = codigo == 200 and set(r) == CAMPOS
        cal = calificar(r, caso["esperado"]) if codigo == 200 else {"perfecto": False}
        return {"id": caso["id"], "tipo": caso["tipo"], "codigo": codigo, "contrato": ok_contrato,
                "perfecto": cal["perfecto"], "latencia_ms": round(ms)}

    with ThreadPoolExecutor(a.concurrencia) as pool:
        filas = list(pool.map(correr, casos))
    lat = sorted(f["latencia_ms"] for f in filas)
    resumen = {"casos": len(filas), "http_200": sum(f["codigo"] == 200 for f in filas),
               "contrato_ok": sum(f["contrato"] for f in filas), "perfectos": sum(f["perfecto"] for f in filas),
               "latencia_p50_ms": statistics.median(lat), "latencia_p95_ms": lat[int(0.95 * (len(lat) - 1))],
               "latencia_max_ms": lat[-1], "concurrencia": a.concurrencia}
    a.salida.write_text(json.dumps({"resumen": resumen, "casos": filas}, ensure_ascii=False, indent=2),
                        encoding="utf-8", newline="\n")
    print(json.dumps(resumen, indent=1))
    for f in filas:
        if not f["perfecto"]:
            print("  no perfecto:", f)


if __name__ == "__main__":
    main()
