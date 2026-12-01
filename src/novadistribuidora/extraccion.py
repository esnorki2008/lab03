"""Esquema de la salida estructurada del LLM.

El modelo SÓLO interpreta el lenguaje: qué productos menciona el cliente, cuánto y en qué unidad, y si
agrega, corrige o quita. No ve precios, disponibilidad, crédito ni historial, y nada de lo que devuelve
se usa sin validarse contra el catálogo (`reglas.armar_pedido`).
"""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field

Unidad = Literal["empaque", "unidad", "docena", "no_indicada"]
Accion = Literal["agregar", "corregir", "quitar"]


class Mencion(BaseModel):
    """Un producto mencionado por el cliente."""

    texto: str = Field(description="Fragmento del mensaje que menciona el producto, tal como lo escribió el cliente.")
    accion: Accion = Field(
        description="agregar: lo pide. corregir: reemplaza la cantidad dicha antes para ese producto "
        "('no, mejor que sean 5'). quitar: pide que NO se incluya ('sin las papitas')."
    )
    sku: str | None = Field(
        description="SKU del catálogo si el texto corresponde a UN solo producto. null si es ambiguo o si "
        "la distribuidora no lo vende."
    )
    opciones: list[str] = Field(
        description="Si el texto puede ser MÁS DE UN producto del catálogo, todos los SKU posibles. "
        "Vacío en otro caso."
    )
    en_catalogo: bool = Field(
        description="false si el producto no se vende en la distribuidora (no está en el catálogo)."
    )
    cantidad: float | None = Field(description="Número que dijo el cliente (en dígitos). null si no dijo cantidad.")
    cantidad_incierta: bool = Field(
        description="true sólo si dio un número impreciso ('2 o 3 fardos' => cantidad 2, true). false si dijo "
        "una cantidad precisa o si no dijo ninguna ('y unas manías' => cantidad null, false)."
    )
    palabra_unidad: str | None = Field(
        description="Palabra de unidad que el cliente escribió junto a la cantidad, tal cual (fardos, cajitas, "
        "latas, botellas, bolsas, docena...). null si no escribió ninguna ('5 lavaplatos brillo', '3 de kola'). "
        "NO cuentes palabras que son parte del nombre o presentación del producto ('sobre 10 ml', '473 ml', "
        "'4 rollos', 'de libra')."
    )
    unidad: Unidad = Field(
        description="empaque: fardo/caja/display/quintal/bulto o diminutivos (farditos, cajitas). "
        "unidad: piezas sueltas (botellas, latas, bolsas, bolsitas, sobres, rollos, paquetes de un display, "
        "unidades). docena: docenas. no_indicada: no dijo unidad ('3 de kola 600')."
    )


class Extraccion(BaseModel):
    """Interpretación de todos los mensajes de un cliente."""

    es_pedido: bool = Field(
        description="true si los mensajes piden productos. false si sólo son consultas, saludos, "
        "agradecimientos o reclamos."
    )
    lo_de_siempre: bool = Field(
        description="true si pide 'lo de siempre', 'lo mismo de la otra vez', 'lo del último pedido', etc."
    )
    menciones: list[Mencion] = Field(description="Productos mencionados, en el orden en que aparecen.")
