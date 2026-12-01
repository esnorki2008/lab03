"""Prueba de resiliencia: interrumpe MLflow con el producto levantado y verifica que la API siga respondiendo,
que /health pase a `degradado` y que vuelva a `ok` (con trazas) cuando MLflow regresa. También verifica
solicitudes inválidas (422) y cliente inexistente (404).

    python scripts/prueba_resiliencia.py [--api http://localhost:8000] [--salida evidencia/resiliencia.json]
"""

from __future__ import annotations

import argparse
import json
import subprocess
import time
import urllib.error
import urllib.request
from pathlib import Path

RAIZ = Path(__file__).resolve().parents[1]
PEDIDO = {"cliente_id": "C001", "fecha_hora": "2026-11-23T15:20",
          "mensajes": ["Buenas, mándeme 2 fardos de kola 600, una caja de aceite", "y 48 latas de energía max"]}


def llamar(url: str, cuerpo: dict | bytes | None = None, timeout: float = 60) -> tuple[int, dict, float]:
    datos = cuerpo if isinstance(cuerpo, bytes) else (json.dumps(cuerpo).encode() if cuerpo is not None else None)
    req = urllib.request.Request(url, data=datos, headers={"Content-Type": "application/json"})
    inicio = time.perf_counter()
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            codigo, cuerpo_r = r.status, r.read()
    except urllib.error.HTTPError as e:
        codigo, cuerpo_r = e.code, e.read()
    return codigo, json.loads(cuerpo_r or b"{}"), round((time.perf_counter() - inicio) * 1000)


def esperar_salud(api: str, estado: str, limite_s: float = 90) -> dict:
    fin = time.time() + limite_s
    while time.time() < fin:
        try:
            _, salud, _ = llamar(f"{api}/health", timeout=5)
            if salud.get("estado") == estado:
                return salud
        except Exception:
            pass
        time.sleep(2)
    raise TimeoutError(f"/health no llegó a {estado!r} en {limite_s}s")


def traza_guardada(mlflow_uri: str, desde_ms: int, marca: str, limite_s: float = 30) -> bool:
    """Busca en MLflow la traza de la solicitud marcada (la exportación es asíncrona: se reintenta)."""
    try:
        import mlflow
    except ImportError:
        return False
    mlflow.set_tracking_uri(mlflow_uri)
    exp = mlflow.get_experiment_by_name("novadistribuidora-pedidos")
    fin = time.time() + limite_s
    while exp and time.time() < fin:
        trazas = mlflow.search_traces(locations=[exp.experiment_id], max_results=20, return_type="list",
                                      filter_string=f"trace.timestamp_ms >= {desde_ms - 120_000}")  # margen: reloj VM
        if any(marca in json.dumps(t.data.request or "", ensure_ascii=False) for t in trazas):
            return True
        time.sleep(2)
    return False


def compose(*args: str) -> None:
    subprocess.run(["docker", "compose", *args], cwd=RAIZ, check=True, capture_output=True)


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--api", default="http://localhost:8000")
    ap.add_argument("--salida", default=str(RAIZ / "evidencia" / "resiliencia.json"))
    ap.add_argument("--mlflow", default="http://localhost:5000")
    a = ap.parse_args()
    api, url = a.api.rstrip("/"), a.api.rstrip("/") + "/v1/pedidos/interpretar"
    pasos: list[dict] = []

    def registrar(paso: str, ok: bool, **detalle) -> None:
        pasos.append({"paso": paso, "ok": ok, **detalle})
        print(("OK   " if ok else "FALLA") + f" {paso} {detalle}")

    salud = esperar_salud(api, "ok")
    registrar("health inicial", salud["estado"] == "ok", health=salud)
    c, r, ms = llamar(url, PEDIDO)
    registrar("pedido con MLflow arriba", c == 200, codigo=c, estado=r.get("estado"), ms=ms)

    for nombre, cuerpo in [
        ("sin mensajes", {**PEDIDO, "mensajes": []}),
        ("fecha mal formada", {**PEDIDO, "fecha_hora": "23/11/2026 15:20"}),
        ("falta cliente_id", {k: v for k, v in PEDIDO.items() if k != "cliente_id"}),
        ("JSON roto", b"{no es json"),
    ]:
        c, r, ms = llamar(url, cuerpo)
        registrar(f"422 {nombre}", c == 422, codigo=c, mensaje=r.get("mensaje"))
    c, r, ms = llamar(url, {**PEDIDO, "cliente_id": "C999"})
    registrar("404 cliente inexistente", c == 404, codigo=c, mensaje=r.get("mensaje"))

    compose("stop", "mlflow")
    try:
        inicio = time.perf_counter()
        _, salud, _ = llamar(f"{api}/health", timeout=10)  # una sola consulta, inmediatamente
        registrar("health inmediatamente después de detener MLflow", salud.get("estado") == "degradado",
                  health=salud, segundos=round(time.perf_counter() - inicio, 2))
        latencias = []
        for i in range(3):
            unico = f"{PEDIDO['mensajes'][0]} (prueba {i}, corrida {int(time.time())})"  # evita la caché
            pedido = {**PEDIDO, "mensajes": [unico, PEDIDO["mensajes"][1]]}
            c, r, ms = llamar(url, pedido)
            latencias.append(ms)
            registrar(f"pedido {i + 1} con MLflow detenido", c == 200 and r.get("total") == 840.0, codigo=c,
                      estado=r.get("estado"), total=r.get("total"), ms=ms)
    finally:
        compose("start", "mlflow")
    salud = esperar_salud(api, "ok", 120)
    registrar("health tras reiniciar MLflow", salud["estado"] == "ok", health=salud)
    desde_ms = int(time.time() * 1000)
    marca = f"gracias (resiliencia {desde_ms})"
    c, r, ms = llamar(url, {**PEDIDO, "mensajes": [*PEDIDO["mensajes"], marca]})
    registrar("pedido tras recuperar MLflow", c == 200, codigo=c, estado=r.get("estado"), ms=ms)
    registrar("la traza posterior a la recuperación quedó en MLflow", traza_guardada(a.mlflow, desde_ms, marca))

    resultado = {"todo_ok": all(p["ok"] for p in pasos), "pasos": pasos}
    Path(a.salida).parent.mkdir(parents=True, exist_ok=True)
    Path(a.salida).write_text(json.dumps(resultado, ensure_ascii=False, indent=2), encoding="utf-8", newline="\n")
    print("\nRESULTADO:", "todo OK" if resultado["todo_ok"] else "HAY FALLAS", "->", a.salida)


if __name__ == "__main__":
    main()
