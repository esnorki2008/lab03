"""Evaluación reproducible en MLflow y comparación de alternativas (calidad, latencia y costo).

Cada alternativa (modelo:variante_de_prompt) se evalúa con `mlflow.genai.evaluate` sobre los casos publicados
(mensajes_dev.jsonl) + los propios (evaluacion/casos_propios.jsonl). Cada solicitud deja su traza; cada
alternativa queda como un run con sus métricas. Calificadores:
  - con código: estado, lineas, precios, total, fecha_entrega, motivos_revision, sustituciones, pendientes,
    perfecto (todo correcto), latencia_ms y costo_usd;
  - juez LLM (opcional, --juez): coherencia y tono de `mensaje_cliente` frente al pedido calculado.

Las respuestas del LLM se guardan en .tmp/cache_llm (con su latencia y costo originales): repetir la
evaluación no vuelve a gastar. --max-usd corta la ejecución si el gasto acumulado lo supera.

    python scripts/evaluar.py --alternativas z-ai/glm-5.3-flash:detallada z-ai/glm-5.3-flash:basica \
        --tracking-uri http://localhost:5000 --max-usd 3
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import statistics
import sys
import threading
import time
from pathlib import Path

RAIZ = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(RAIZ / "src"))
os.environ.setdefault("MLFLOW_DISABLE_AGENT_HINT", "1")

import mlflow  # noqa: E402
from mlflow.entities import Feedback  # noqa: E402
from mlflow.genai.scorers import scorer  # noqa: E402
from pydantic import BaseModel, Field  # noqa: E402

from novadistribuidora.calificacion import CRITERIOS, calificar, cargar_casos  # noqa: E402
from novadistribuidora.config import obtener_ajustes  # noqa: E402
from novadistribuidora.datos import cargar_catalogo  # noqa: E402
from novadistribuidora.llm import ExtractorLLM  # noqa: E402
from novadistribuidora.observabilidad import Observabilidad  # noqa: E402
from novadistribuidora.prompts import construir_sistema  # noqa: E402
from novadistribuidora.schemas import SolicitudPedido  # noqa: E402
from novadistribuidora.servicio import ServicioPedidos  # noqa: E402

CASOS_POR_DEFECTO = [RAIZ / "raw_data" / "ejemplos" / "mensajes_dev.jsonl", RAIZ / "evaluacion" / "casos_propios.jsonl"]


# --------------------------------------------------------------------------- calificadores con código
def _criterio(nombre: str):
    def fn(outputs: dict, expectations: dict) -> bool:
        if not outputs or "error" in outputs:
            return False
        return calificar(outputs, expectations["esperado"])[nombre]

    fn.__name__ = nombre
    return scorer(name=nombre)(fn)


CALIFICADORES = [_criterio(c) for c in (*CRITERIOS, "perfecto")]


@scorer(name="latencia_ms")
def latencia_ms(outputs: dict) -> float:
    return float((outputs or {}).get("_uso", {}).get("latencia_ms", 0.0))


@scorer(name="costo_usd")
def costo_usd(outputs: dict) -> float:
    return float((outputs or {}).get("_uso", {}).get("costo_usd", 0.0))


# --------------------------------------------------------------------------- juez LLM del mensaje al cliente
class Veredicto(BaseModel):
    coherente: bool = Field(description="true si NADA de lo que dice contradice el pedido calculado: productos y "
                            "cantidades de las líneas, sustituciones, total y fecha coinciden, y no promete entregar "
                            "pendientes ni agotados. No exige mencionar cada pendiente ni repetir el texto del "
                            "cliente; en fuera_de_alcance basta con agradecer y derivar a un asesor.")
    cordial: bool = Field(description="true si es breve, en español y en tono cordial.")
    revision_ok: bool = Field(description="true si, cuando el estado es requiere_revision, dice que un asesor lo "
                              "confirmará (o si el estado no es requiere_revision).")
    razon: str = Field(description="Una frase que justifique el veredicto.")


_DIAS = ["lunes", "martes", "miércoles", "jueves", "viernes", "sábado", "domingo"]


def _pedido_para_juez(outputs: dict, catalogo) -> dict:
    """Pedido legible para el juez: nombres y unidad de venta del catálogo y el día de la semana de la entrega."""
    from datetime import date

    pedido = {k: v for k, v in outputs.items() if k not in ("mensaje_cliente", "_uso")}
    nombre = lambda sku: catalogo.productos[sku].nombre if sku in catalogo.productos else sku  # noqa: E731
    pedido["lineas"] = [{**x, "producto": nombre(x["sku"]),
                         "unidad_venta": catalogo.productos[x["sku"]].unidad_venta} for x in pedido.get("lineas", [])]
    pedido["sustituciones"] = [{**x, "producto_solicitado": nombre(x["sku_solicitado"]),
                                "producto_entregado": nombre(x["sku_entregado"])}
                               for x in pedido.get("sustituciones", [])]
    pedido["pendientes"] = [{**x, "productos": [nombre(s) for s in x.get("opciones", [])]}
                            for x in pedido.get("pendientes", [])]
    if pedido.get("fecha_entrega"):
        pedido["dia_semana_entrega"] = _DIAS[date.fromisoformat(pedido["fecha_entrega"]).weekday()]
    return pedido


def construir_juez(ajustes, modelo: str, presupuesto: "Presupuesto", catalogo):
    from langchain_openai import ChatOpenAI

    llm = ChatOpenAI(model=modelo, api_key=ajustes.openrouter_api_key, base_url=ajustes.openrouter_base_url,
                     temperature=0, timeout=60, max_retries=2,
                     extra_body={"usage": {"include": True}, "reasoning": {"effort": "low", "exclude": True}})
    cadena = llm.with_structured_output(Veredicto, method="json_schema", strict=True, include_raw=True)

    @scorer(name="juez_mensaje_cliente")
    def juez(outputs: dict) -> Feedback:
        if not outputs or "error" in outputs:
            return Feedback(value=False, rationale="sin respuesta")
        pedido = _pedido_para_juez(outputs, catalogo)
        presupuesto.verificar()
        res = cadena.invoke(
            "Evalúa el mensaje de confirmación que una distribuidora envía a un cliente por WhatsApp. Política: "
            "breve y cordial, en español; no promete productos agotados ni pendientes; no menciona precios "
            "distintos a los calculados; si el pedido requiere revisión, dice que un asesor lo confirmará. "
            "Las sustituciones ya están incluidas en las líneas. El día de la semana de la entrega ya está "
            "calculado en dia_semana_entrega: no lo recalcules.\n"
            f"PEDIDO CALCULADO (fuente de verdad):\n{json.dumps(pedido, ensure_ascii=False)}\n\n"
            f"MENSAJE AL CLIENTE:\n{outputs.get('mensaje_cliente', '')}"
        )
        uso = (getattr(res.get("raw"), "response_metadata", {}) or {}).get("token_usage") or {}
        presupuesto.sumar(float(uso.get("cost") or 0.0))
        v: Veredicto | None = res.get("parsed")
        if v is None:
            return Feedback(value=False, rationale=f"el juez no devolvió un veredicto: {res.get('parsing_error')}")
        return Feedback(value=v.coherente and v.cordial and v.revision_ok, rationale=v.razon)

    return juez


# --------------------------------------------------------------------------- ejecución de una alternativa
class Presupuesto:
    def __init__(self, maximo: float) -> None:
        self.maximo, self.gastado, self._lock = maximo, 0.0, threading.Lock()

    def sumar(self, usd: float) -> None:
        with self._lock:
            self.gastado += usd

    def verificar(self) -> None:
        if self.gastado > self.maximo:
            raise RuntimeError(f"Presupuesto agotado: {self.gastado:.4f} USD > {self.maximo} USD")


def evaluar_alternativa(nombre: str, modelo: str, variante: str, casos: list[dict], ajustes, catalogo,
                        presupuesto: Presupuesto, experimento: str, juez=None, cache_dir: Path | None = None) -> dict:
    extractor = ExtractorLLM(ajustes, catalogo, modelo=modelo, variante=variante,
                             cache_dir=cache_dir or RAIZ / ".tmp" / "cache_llm")
    obs = Observabilidad(mlflow.get_tracking_uri(), experimento)  # mismo experimento que los runs de evaluación
    obs.revisar()
    servicio = ServicioPedidos(catalogo, extractor, obs, ajustes.hora_corte,
                               etiquetas={"alternativa": nombre, "variante_prompt": variante, "origen": "evaluacion"})
    filas: dict[tuple, dict] = {}
    lock = threading.Lock()
    version_prompt = hashlib.sha256(construir_sistema(catalogo, variante).encode("utf-8")).hexdigest()[:8]

    def predecir(cliente_id: str, fecha_hora: str, mensajes: list[str]) -> dict:
        presupuesto.verificar()
        sol = SolicitudPedido(cliente_id=cliente_id, fecha_hora=fecha_hora, mensajes=mensajes)
        inicio = time.perf_counter()
        try:
            resp, uso = servicio.interpretar_con_uso(sol)  # una sola llamada, dentro de la traza
            respuesta = resp.model_dump()
        except Exception as exc:
            return {"error": f"{type(exc).__name__}: {exc}"}
        total_ms = (time.perf_counter() - inicio) * 1000
        latencia = uso.latencia_llm_ms if uso.desde_cache else total_ms  # caché: latencia original
        if not uso.desde_cache:
            presupuesto.sumar(uso.costo_usd)
        respuesta["_uso"] = {"latencia_ms": round(latencia, 1), "costo_usd": uso.costo_usd,
                             "tokens_entrada": uso.tokens_entrada, "tokens_salida": uso.tokens_salida}
        with lock:
            filas[(cliente_id, fecha_hora, tuple(mensajes))] = respuesta
        return respuesta

    # expectations envuelto en una clave: MLflow no admite expectativas con valor null (fecha_entrega)
    datos = [{"inputs": c["entrada"], "expectations": {"esperado": c["esperado"]},
              "tags": {"caso": c["id"], "tipo": c["tipo"], "origen": c["_origen"]}} for c in casos]
    scorers = [*CALIFICADORES, latencia_ms, costo_usd] + ([juez] if juez else [])
    with mlflow.start_run(run_name=nombre) as run:
        mlflow.log_params({"modelo": modelo, "variante_prompt": variante, "version_prompt": version_prompt,
                           "casos": len(casos),
                           "reasoning_effort": ajustes.llm_reasoning_effort, "temperatura": ajustes.llm_temperature})
        resultado = mlflow.genai.evaluate(data=datos, predict_fn=predecir, scorers=scorers)
        tasa_juez = (resultado.metrics or {}).get("juez_mensaje_cliente/mean") if juez else None

        # resumen propio por caso (independiente del formato interno de MLflow)
        detalle = []
        for c in casos:
            e = c["entrada"]
            r = filas.get((e["cliente_id"], e["fecha_hora"], tuple(e["mensajes"])), {"error": "sin respuesta"})
            cal = calificar(r, c["esperado"]) if "error" not in r else {k: False for k in (*CRITERIOS, "perfecto")}
            detalle.append({"id": c["id"], "tipo": c["tipo"], "origen": c["_origen"], **cal,
                            "error": r.get("error"), **r.get("_uso", {})})
        lat = [d["latencia_ms"] for d in detalle if d.get("latencia_ms")]
        resumen = {
            "alternativa": nombre, "modelo": modelo, "variante_prompt": variante, "version_prompt": version_prompt,
            "casos": len(casos),
            **{f"exactitud_{k}": round(sum(d[k] for d in detalle) / len(detalle), 4) for k in (*CRITERIOS, "perfecto")},
            "perfectos_dev": sum(d["perfecto"] for d in detalle if d["origen"] == "mensajes_dev"),
            "perfectos_propios": sum(d["perfecto"] for d in detalle if d["origen"] == "casos_propios"),
            "errores": sum(1 for d in detalle if d["error"]),
            "latencia_p50_ms": round(statistics.median(lat), 0) if lat else None,
            "latencia_p95_ms": round(statistics.quantiles(lat, n=20)[18], 0) if len(lat) >= 20 else None,
            "costo_total_usd": round(sum(d.get("costo_usd", 0) for d in detalle), 5),
            "costo_por_pedido_usd": round(sum(d.get("costo_usd", 0) for d in detalle) / len(detalle), 6),
            "juez_mensaje_cliente": round(tasa_juez, 4) if tasa_juez is not None else None,
            "run_id": run.info.run_id,
        }
        mlflow.log_metrics({k: v for k, v in resumen.items() if isinstance(v, (int, float)) and v is not None})
        mlflow.log_dict({"resumen": resumen, "detalle": detalle}, "comparacion/detalle.json")
    obs.detener()
    return {"resumen": resumen, "detalle": detalle}


def _fmt(valor, formato: str) -> str:
    return "—" if valor is None else format(valor, formato)


def escribir_tabla(resumenes: list[dict], ruta: Path) -> None:
    """Tabla Markdown de la comparación (evidencia/comparacion/resumen.md)."""
    filas = ["| Alternativa | Prompt | Casos | Perfectos (dev / propios) | Estado | Líneas | Pendientes | "
             "Juez mensaje | Latencia p50 / p95 (ms) | Costo total (USD) | Costo por pedido (USD) | Errores |",
             "|---|---|---|---|---|---|---|---|---|---|---|---|"]
    for r in resumenes:
        filas.append(
            f"| {r['alternativa']} | {r.get('version_prompt', '—')} | {r['casos']} | "
            f"{r['exactitud_perfecto']:.1%} ({r['perfectos_dev']} / {r['perfectos_propios']}) | "
            f"{r['exactitud_estado']:.1%} | {r['exactitud_lineas']:.1%} | {r['exactitud_pendientes']:.1%} | "
            f"{_fmt(r.get('juez_mensaje_cliente'), '.1%')} | {_fmt(r['latencia_p50_ms'], '.0f')} / "
            f"{_fmt(r['latencia_p95_ms'], '.0f')} | {r['costo_total_usd']:.4f} | {r['costo_por_pedido_usd']:.6f} | "
            f"{r['errores']} |")
    ruta.write_text("\n".join(filas) + "\n", encoding="utf-8", newline="\n")


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--alternativas", nargs="+", default=["z-ai/glm-5.3-flash:detallada"],
                    help="modelo:variante (variante = detallada | basica)")
    ap.add_argument("--casos", nargs="+", type=Path, default=CASOS_POR_DEFECTO)
    ap.add_argument("--tracking-uri", default=os.getenv("MLFLOW_EVAL_URI", "http://localhost:5000"))
    ap.add_argument("--experimento", default="novadistribuidora-evaluacion")
    ap.add_argument("--max-usd", type=float, default=3.0)
    ap.add_argument("--juez", action="store_true", help="agrega el juez LLM de mensaje_cliente (usa LLM_MODEL_JUEZ)")
    ap.add_argument("--limite", type=int, default=0, help="sólo los primeros N casos (prueba rápida)")
    ap.add_argument("--salida", type=Path, default=RAIZ / "evidencia" / "comparacion")
    ap.add_argument("--cache-dir", type=Path, default=RAIZ / ".tmp" / "cache_llm",
                    help="caché de respuestas del LLM (otra carpeta = otra muestra del modelo)")
    ap.add_argument("--sufijo", default="", help="se agrega al nombre de la alternativa (p. ej. 'repeticion')")
    a = ap.parse_args()

    os.environ["MLFLOW_TRACKING_URI"] = a.tracking_uri
    ajustes = obtener_ajustes()
    catalogo = cargar_catalogo(ajustes.datos_dir)
    casos = cargar_casos(*a.casos)
    if a.limite:
        casos = casos[: a.limite]
    mlflow.set_tracking_uri(a.tracking_uri)
    mlflow.set_experiment(a.experimento)
    os.environ["LOGNAME"] = "evaluacion"  # mlflow.user genérico (no el usuario del sistema)
    mlflow.langchain.autolog(silent=True)
    os.environ.setdefault("MLFLOW_GENAI_EVAL_MAX_WORKERS", "8")
    presupuesto = Presupuesto(a.max_usd)
    juez = construir_juez(ajustes, ajustes.llm_model_juez, presupuesto, catalogo) if a.juez else None

    a.salida.mkdir(parents=True, exist_ok=True)
    resumenes = []
    for alt in a.alternativas:
        modelo, _, variante = alt.partition(":")
        variante = variante or "detallada"
        nombre = f"{modelo.split('/')[-1]}·{variante}" + (f"·{a.sufijo}" if a.sufijo else "")
        print(f"\n=== {nombre}: {len(casos)} casos (gastado hasta ahora {presupuesto.gastado:.4f} USD)")
        res = evaluar_alternativa(nombre, modelo, variante, casos, ajustes, catalogo, presupuesto, a.experimento,
                                  juez, a.cache_dir)
        resumenes.append(res["resumen"])
        archivo = a.salida / f"{nombre.replace('·', '__').replace('/', '_')}.json"
        archivo.write_text(json.dumps(res, ensure_ascii=False, indent=2), encoding="utf-8", newline="\n")
        print(json.dumps(res["resumen"], ensure_ascii=False, indent=1))
    # se combina con resúmenes de ejecuciones anteriores (una fila por alternativa, la más reciente gana)
    archivo_resumen = a.salida / "resumen.json"
    previos = json.loads(archivo_resumen.read_text(encoding="utf-8")) if archivo_resumen.exists() else []
    nuevos = {r["alternativa"] for r in resumenes}
    combinados = [r for r in previos if r["alternativa"] not in nuevos] + resumenes
    archivo_resumen.write_text(json.dumps(combinados, ensure_ascii=False, indent=2), encoding="utf-8", newline="\n")
    escribir_tabla(combinados, a.salida / "resumen.md")
    print(f"\nGasto de esta ejecución: {presupuesto.gastado:.4f} USD")


if __name__ == "__main__":
    main()
