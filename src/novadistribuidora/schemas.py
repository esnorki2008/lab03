"""Contrato del servicio (Anexo). Referencia para la API: no omitir ni renombrar campos."""

from __future__ import annotations

import re
from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator

from novadistribuidora.config import obtener_ajustes

Motivo = Literal["producto_ambiguo", "producto_no_existe", "agotado_sin_sustituto", "cantidad_no_convertible",
                 "credito_excedido"]
_FECHA = re.compile(r"\d{4}-\d{2}-\d{2}T\d{2}:\d{2}")
Estado = Literal["confirmado", "requiere_revision", "fuera_de_alcance"]


class SolicitudPedido(BaseModel):
    cliente_id: str = Field(min_length=1, max_length=20, examples=["C001"])
    fecha_hora: str = Field(description="Recepción del último mensaje, AAAA-MM-DDTHH:MM (hora de Guatemala).",
                            examples=["2026-11-23T15:20"])
    mensajes: list[str] = Field(examples=[["Buenas, mándeme 2 fardos de kola 600, una caja de aceite",
                                           "y 48 latas de energía max"]])

    @field_validator("cliente_id")
    @classmethod
    def _cliente(cls, v: str) -> str:
        v = v.strip().upper()
        if not v:
            raise ValueError("cliente_id no puede estar vacío")
        return v

    @field_validator("fecha_hora")
    @classmethod
    def _fecha(cls, v: str) -> str:
        v = v.strip()
        try:
            if not _FECHA.fullmatch(v):
                raise ValueError
            dt = datetime.strptime(v, "%Y-%m-%dT%H:%M")
        except ValueError:
            raise ValueError("fecha_hora debe tener el formato AAAA-MM-DDTHH:MM y ser una fecha válida "
                             "(p. ej. 2026-11-23T15:20)") from None
        return dt.strftime("%Y-%m-%dT%H:%M")

    @field_validator("mensajes")
    @classmethod
    def _mensajes(cls, v: list[str]) -> list[str]:
        ajustes = obtener_ajustes()
        if not v:
            raise ValueError("mensajes no puede estar vacío: envíe al menos un mensaje del cliente")
        if len(v) > ajustes.max_mensajes:
            raise ValueError(f"mensajes admite como máximo {ajustes.max_mensajes} elementos")
        for m in v:
            if len(m) > ajustes.max_caracteres_mensaje:
                raise ValueError(f"cada mensaje admite como máximo {ajustes.max_caracteres_mensaje} caracteres")
        limpios = [m.strip() for m in v]
        if not any(limpios):
            raise ValueError("mensajes no puede contener sólo textos vacíos")
        return [m for m in limpios if m]

    @property
    def recepcion(self) -> datetime:
        return datetime.strptime(self.fecha_hora, "%Y-%m-%dT%H:%M")


class LineaOut(BaseModel):
    sku: str
    cantidad: int
    precio_unitario: float
    descuento_pct: int | float
    subtotal: float


class SustitucionOut(BaseModel):
    sku_solicitado: str
    sku_entregado: str
    cantidad: int


class PendienteOut(BaseModel):
    motivo: Motivo
    texto: str
    opciones: list[str]


class RespuestaPedido(BaseModel):
    model_config = ConfigDict(json_schema_extra={"description": "Pedido propuesto (Anexo del enunciado)."})

    cliente_id: str
    estado: Estado
    lineas: list[LineaOut]
    total: float
    fecha_entrega: str | None
    sustituciones: list[SustitucionOut]
    pendientes: list[PendienteOut]
    motivos_revision: list[Motivo]
    mensaje_cliente: str


class Salud(BaseModel):
    estado: Literal["ok", "degradado"]
    motivo: str | None = None
    dependencias: dict[str, str] = Field(default_factory=dict)
    modelo: str | None = None
