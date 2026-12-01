"""Aplicación FastAPI. Los endpoints sólo traducen HTTP <-> `ServicioPedidos`: nada de reglas aquí."""

from __future__ import annotations

import logging
from collections.abc import Callable
from contextlib import asynccontextmanager
from dataclasses import dataclass

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from starlette.exceptions import HTTPException as StarletteHTTPException

from novadistribuidora import __version__
from novadistribuidora.llm import ErrorLLM
from novadistribuidora.observabilidad import Observabilidad
from novadistribuidora.schemas import RespuestaPedido, Salud, SolicitudPedido
from novadistribuidora.servicio import ClienteNoEncontrado, ServicioPedidos

log = logging.getLogger(__name__)


@dataclass
class Componentes:
    servicio: ServicioPedidos
    observabilidad: Observabilidad
    llm_configurado: bool = True
    modelo: str | None = None


def _explicar(errores: list[dict]) -> str:
    partes = []
    for e in errores:
        campo = ".".join(str(x) for x in e.get("loc", []) if x != "body") or "cuerpo"
        msg = str(e.get("msg", "valor inválido")).removeprefix("Value error, ")
        tipo = e.get("type", "")
        if tipo == "missing":
            msg = "campo obligatorio faltante"
        elif tipo == "json_invalid":
            msg = "el cuerpo no es un JSON válido"
        elif tipo in ("string_type", "list_type", "dict_type"):
            msg = f"tipo inválido ({msg})"
        partes.append(f"{campo}: {msg}")
    return "Solicitud inválida. " + "; ".join(partes)


def create_app(fabrica: Callable[[], Componentes] | None = None) -> FastAPI:
    """`fabrica` construye los componentes (las pruebas inyectan dobles sin LLM ni MLflow)."""

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        comp = (fabrica or componentes_por_defecto)()
        comp.observabilidad.iniciar()
        app.state.comp = comp
        yield
        comp.observabilidad.detener()

    app = FastAPI(
        title="NovaDistribuidora · Toma de pedidos por WhatsApp",
        version=__version__,
        description="Convierte mensajes informales de WhatsApp en pedidos estructurados y verificables.",
        lifespan=lifespan,
    )

    @app.exception_handler(RequestValidationError)
    async def _validacion(_: Request, exc: RequestValidationError) -> JSONResponse:
        errores = exc.errors()
        detalle = [{"campo": ".".join(str(x) for x in e.get("loc", []) if x != "body"),
                    "error": str(e.get("msg", "")), "tipo": e.get("type")} for e in errores]
        return JSONResponse(status_code=422, content={"mensaje": _explicar(errores), "detail": detalle})

    @app.exception_handler(StarletteHTTPException)
    async def _http(_: Request, exc: StarletteHTTPException) -> JSONResponse:
        # Starlette responde 400 si el cuerpo no se puede leer (p. ej. no es UTF-8): para el contrato es una
        # solicitud inválida (422).
        if exc.status_code == 400:
            texto = f"Solicitud inválida. cuerpo: no se pudo leer como JSON UTF-8 ({exc.detail})"
            return JSONResponse(status_code=422, content={"mensaje": texto, "detail": texto})
        return JSONResponse(status_code=exc.status_code, content={"mensaje": str(exc.detail), "detail": exc.detail},
                            headers=getattr(exc, "headers", None))

    @app.post("/v1/pedidos/interpretar", response_model=RespuestaPedido,
              responses={404: {"description": "Cliente inexistente"}, 422: {"description": "Solicitud inválida"},
                         503: {"description": "El modelo de lenguaje no está disponible"}})
    def interpretar(solicitud: SolicitudPedido, request: Request):
        comp: Componentes = request.app.state.comp
        try:
            return comp.servicio.interpretar(solicitud)
        except ClienteNoEncontrado as exc:
            return JSONResponse(status_code=404, content={"mensaje": str(exc), "detail": str(exc)})
        except ErrorLLM as exc:
            log.error("Fallo del LLM: %s", exc)
            texto = "No fue posible interpretar el pedido en este momento; intente de nuevo."
            return JSONResponse(status_code=503, content={"mensaje": texto, "detail": texto})

    @app.get("/health", response_model=Salud, response_model_exclude_none=True)
    def health(request: Request) -> Salud:
        comp: Componentes = request.app.state.comp
        obs = comp.observabilidad
        obs.revisar_si_vieja(max_edad_s=0.25)
        dependencias = {
            "datos": "ok",
            "mlflow": "ok" if obs.disponible else "no_disponible",
            "llm": "configurado" if comp.llm_configurado else "sin_clave",
        }
        motivos = []
        if not obs.disponible:
            motivos.append(obs.motivo or "MLflow no disponible")
        if not comp.llm_configurado:
            motivos.append("OPENROUTER_API_KEY no está configurada")
        return Salud(estado="degradado" if motivos else "ok", motivo="; ".join(motivos) or None,
                     dependencias=dependencias, modelo=comp.modelo)

    @app.get("/", include_in_schema=False)
    def raiz() -> dict:
        return {"servicio": "novadistribuidora", "version": __version__, "docs": "/docs"}

    return app


def componentes_por_defecto() -> Componentes:
    from novadistribuidora.config import obtener_ajustes
    from novadistribuidora.datos import cargar_catalogo
    from novadistribuidora.llm import ExtractorLLM

    ajustes = obtener_ajustes()
    catalogo = cargar_catalogo(ajustes.datos_dir)
    obs = Observabilidad(ajustes.mlflow_tracking_uri, ajustes.mlflow_experiment, ajustes.intervalo_salud_s,
                         ajustes.timeout_salud_s)
    extractor = ExtractorLLM(ajustes, catalogo)
    servicio = ServicioPedidos(catalogo, extractor, obs, ajustes.hora_corte,
                               etiquetas={"variante_prompt": ajustes.variante_prompt, "origen": "api"})
    return Componentes(servicio, obs, ajustes.llm_configurado, ajustes.llm_model)
