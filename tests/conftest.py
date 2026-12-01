"""Fixtures sin servicios externos: catálogo SINTÉTICO (no los datos publicados), extractor falso y
observabilidad sin MLflow. Las pruebas no llaman al modelo."""

from __future__ import annotations

from datetime import date
from pathlib import Path

import pandas as pd
import pytest

from novadistribuidora.datos import Catalogo, cargar_catalogo
from novadistribuidora.extraccion import Extraccion, Mencion
from novadistribuidora.llm import ErrorLLM, Uso


def escribir_datos_sinteticos(directorio: Path) -> Path:
    d = directorio / "datos"
    d.mkdir(parents=True, exist_ok=True)
    productos = [
        # sku, nombre, marca, categoria, presentacion, unidad_venta, upe, precio, disponible, sustituto
        ("B01", "Kola Test 600 ml", "Kola", "bebidas", "600 ml", "fardo", 24, 120.0, True, None),
        ("B02", "Kola Test 1.5 L", "Kola", "bebidas", "1.5 L", "fardo", 12, 144.0, True, None),
        ("B03", "Kola Test 3 L", "Kola", "bebidas", "3 L", "fardo", 6, 132.0, False, "B02"),
        ("A02", "Arroz Test quintal", "Arroz", "abarrotes", "100 lb", "quintal", 1, 480.0, True, None),
        ("A06", "Aceite Dorado Test 750 ml", "Dorado", "abarrotes", "750 ml", "caja", 12, 228.0, True, None),
        ("A07", "Aceite Palma Test 750 ml", "Palma", "abarrotes", "750 ml", "caja", 12, 192.0, False, "A06"),
        ("A15", "Sopa Test 64 g", "Sopa", "abarrotes", "64 g", "caja", 24, 120.0, True, None),
        ("S04", "Chicharritos Test 30 g", "Chich", "snacks", "20 bolsitas", "display", 20, 50.0, True, None),
        ("P02", "Shampoo Test sobre 10 ml", "Brisa", "cuidado_personal", "24 sobres", "display", 24, 36.0, True, None),
        ("P04", "Desodorante Test 50 ml", "Fresco", "cuidado_personal", "50 ml", "caja", 12, 216.0, False, None),
        ("L03", "Cloro Test 1 L", "Blanco", "limpieza", "1 L", "caja", 12, 108.0, True, None),
        ("L04", "Papel Test 4 rollos", "Suave", "limpieza", "4 rollos", "fardo", 12, 216.0, True, None),
        ("L06", "Lavaplatos Test 450 g", "Brillo", "limpieza", "450 g", "caja", 12, 180.0, True, None),
    ]
    cols = ["sku", "nombre", "marca", "categoria", "presentacion", "unidad_venta", "unidades_por_empaque",
            "precio", "disponible", "sustituto_sku"]
    pd.DataFrame(productos, columns=cols).to_parquet(d / "productos.parquet")
    pd.DataFrame([("B01", "kola 600"), ("A06", "aceite dorado")], columns=["sku", "alias"]).to_parquet(
        d / "sinonimos.parquet")
    pd.DataFrame([("bebidas", 10, 3), ("bebidas", 20, 5), ("abarrotes", 5, 2), ("abarrotes", 10, 4),
                  ("snacks", 10, 3), ("limpieza", 6, 3), ("limpieza", 12, 5), ("cuidado_personal", 6, 3)],
                 columns=["categoria", "cantidad_minima", "descuento_pct"]).to_parquet(d / "precios_escala.parquet")
    pd.DataFrame([
        ("C001", "Tienda Uno", "Ana", "Mixco", "lunes,jueves", 8000, 1200),
        ("C002", "Tienda Dos", "Beto", "Mixco", "sábado", 5000, 4600),
        ("C003", "Tienda Tres", "Ceci", "Mixco", "lunes,miércoles,viernes", 1000, 0),
    ], columns=["cliente_id", "nombre_tienda", "propietario", "municipio", "dias_visita", "limite_credito",
                "saldo_pendiente"]).to_parquet(d / "clientes.parquet")
    pd.DataFrame([
        ("PED-1", "C001", date(2026, 11, 2), "B01", 2, "entregado"),
        ("PED-1", "C001", date(2026, 11, 2), "A07", 1, "entregado"),
        ("PED-2", "C001", date(2026, 11, 5), "B03", 3, "entregado"),
        ("PED-2", "C001", date(2026, 11, 5), "P04", 1, "entregado"),
        ("PED-2", "C001", date(2026, 11, 5), "L03", 2, "entregado"),
        ("PED-2", "C001", date(2026, 11, 5), "A06", 2, "entregado"),
        ("PED-2", "C001", date(2026, 11, 5), "A07", 1, "entregado"),
        ("PED-3", "C001", date(2026, 11, 9), "A06", 9, "cancelado"),
        ("PED-4", "C002", date(2026, 11, 7), "B01", 1, "cancelado"),
    ], columns=["pedido_id", "cliente_id", "fecha_entrega", "sku", "cantidad", "estado"]).to_parquet(
        d / "historial_pedidos.parquet")
    return directorio


@pytest.fixture(scope="session")
def catalogo(tmp_path_factory) -> Catalogo:
    return cargar_catalogo(escribir_datos_sinteticos(tmp_path_factory.mktemp("datos")))


def M(texto, sku=None, cantidad=None, palabra=None, accion="agregar", opciones=None, en_catalogo=True,  # noqa: N802
      unidad="no_indicada", incierta=False):
    return Mencion(texto=texto, accion=accion, sku=sku, opciones=opciones or [], en_catalogo=en_catalogo,
                   cantidad=cantidad, cantidad_incierta=incierta, palabra_unidad=palabra, unidad=unidad)


def E(*menciones, pedido=True, siempre=False):  # noqa: N802
    return Extraccion(es_pedido=pedido, lo_de_siempre=siempre, menciones=list(menciones))


class ExtractorFalso:
    """Devuelve extracciones predefinidas por mensaje; registra cuántas veces se llamó."""

    def __init__(self, respuestas: dict[str, Extraccion] | None = None, falla: bool = False) -> None:
        self.respuestas = respuestas or {}
        self.falla = falla
        self.llamadas = 0

    def extraer(self, mensajes: list[str]) -> tuple[Extraccion, Uso]:
        self.llamadas += 1
        if self.falla:
            raise ErrorLLM("modelo caído (simulado)")
        return self.respuestas.get(" | ".join(mensajes), E(pedido=False)), Uso("falso", 10, 5, 0.0001, 1.0)
