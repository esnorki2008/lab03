"""Caso de uso: interpretar los mensajes de un cliente y proponer el pedido.

extracción (LLM, salida estructurada)  ->  reglas de negocio (código)  ->  mensaje (plantilla)
"""

from __future__ import annotations

import time
from dataclasses import asdict

from novadistribuidora.datos import Catalogo, fecha_iso
from novadistribuidora.llm import Extractor, Uso
from novadistribuidora.mensaje import redactar
from novadistribuidora.observabilidad import Observabilidad
from novadistribuidora.reglas import Pedido, armar_pedido
from novadistribuidora.schemas import RespuestaPedido, SolicitudPedido


class ClienteNoEncontrado(LookupError):
    pass


class ServicioPedidos:
    def __init__(self, catalogo: Catalogo, extractor: Extractor, observabilidad: Observabilidad,
                 hora_corte: str = "14:00", etiquetas: dict[str, str] | None = None) -> None:
        self.catalogo = catalogo
        self.extractor = extractor
        self.obs = observabilidad
        self.hora_corte = hora_corte
        self.etiquetas = etiquetas or {}

    def interpretar(self, solicitud: SolicitudPedido) -> RespuestaPedido:
        return self.interpretar_con_uso(solicitud)[0]

    def interpretar_con_uso(self, solicitud: SolicitudPedido) -> tuple[RespuestaPedido, Uso]:
        """Igual que `interpretar`, pero también devuelve el consumo del LLM (para la evaluación)."""
        cliente = self.catalogo.cliente(solicitud.cliente_id)
        if cliente is None:
            raise ClienteNoEncontrado(f"No existe el cliente {solicitud.cliente_id}")

        inicio = time.perf_counter()
        with self.obs.span("interpretar_pedido", "CHAIN", solicitud.model_dump()) as raiz:
            with self.obs.span("extraer_menciones", "PARSER", {"mensajes": solicitud.mensajes}) as s:
                extraccion, uso = self.extractor.extraer(solicitud.mensajes)
                s.set_outputs(extraccion.model_dump())
            with self.obs.span("aplicar_politicas", "CHAIN", extraccion.model_dump()) as s:
                pedido = armar_pedido(extraccion, cliente, self.catalogo, solicitud.recepcion, self.hora_corte,
                                      solicitud.mensajes)
                s.set_outputs(_pedido_dict(pedido))
            with self.obs.span("redactar_mensaje", "CHAIN") as s:
                mensaje = redactar(pedido, self.catalogo, solicitud.recepcion)
                s.set_outputs(mensaje)

            respuesta = RespuestaPedido(cliente_id=cliente.cliente_id, mensaje_cliente=mensaje, **_pedido_dict(pedido))
            uso_attrs = {
                "modelo": uso.modelo, "tokens_entrada": uso.tokens_entrada, "tokens_salida": uso.tokens_salida,
                "costo_usd": uso.costo_usd, "latencia_llm_ms": uso.latencia_llm_ms, "desde_cache": uso.desde_cache,
                "latencia_total_ms": round((time.perf_counter() - inicio) * 1000, 1),
            }
            raiz.set_attributes(uso_attrs)
            raiz.set_outputs(respuesta.model_dump())
            self.obs.etiquetar_traza({"cliente_id": cliente.cliente_id, "estado": pedido.estado,
                                      "modelo": uso.modelo, **self.etiquetas})
        return respuesta, uso


def _pedido_dict(p: Pedido) -> dict:
    return {
        "estado": p.estado,
        "lineas": [asdict(linea) for linea in p.lineas],
        "total": p.total,
        "fecha_entrega": fecha_iso(p.fecha_entrega),
        "sustituciones": [asdict(s) for s in p.sustituciones],
        "pendientes": [asdict(x) for x in p.pendientes],
        "motivos_revision": list(p.motivos_revision),
    }
