"""Carga y valida los datos publicados (catálogo, alias, escalas, clientes e historial)."""

from __future__ import annotations

import unicodedata
from dataclasses import dataclass
from datetime import date
from pathlib import Path

import pandas as pd

DIAS_SEMANA = {"lunes": 0, "martes": 1, "miercoles": 2, "jueves": 3, "viernes": 4, "sabado": 5, "domingo": 6}

_COLUMNAS = {
    "productos": {"sku", "nombre", "marca", "categoria", "presentacion", "unidad_venta",
                  "unidades_por_empaque", "precio", "disponible", "sustituto_sku"},
    "sinonimos": {"sku", "alias"},
    "precios_escala": {"categoria", "cantidad_minima", "descuento_pct"},
    "clientes": {"cliente_id", "nombre_tienda", "dias_visita", "limite_credito", "saldo_pendiente"},
    "historial_pedidos": {"pedido_id", "cliente_id", "fecha_entrega", "sku", "cantidad", "estado"},
}


def sin_acentos(texto: str) -> str:
    """Minúsculas y sin tildes (para comparar nombres de días o alias)."""
    nfkd = unicodedata.normalize("NFKD", str(texto))
    return "".join(c for c in nfkd if not unicodedata.combining(c)).lower().strip()


@dataclass(frozen=True)
class Producto:
    sku: str
    nombre: str
    marca: str
    categoria: str
    presentacion: str
    unidad_venta: str
    unidades_por_empaque: int
    precio: float
    disponible: bool
    sustituto_sku: str | None


@dataclass(frozen=True)
class Cliente:
    cliente_id: str
    nombre_tienda: str
    dias_visita: tuple[int, ...]  # 0 = lunes ... 6 = domingo
    limite_credito: float
    saldo_pendiente: float


@dataclass(frozen=True)
class Escala:
    cantidad_minima: int
    descuento_pct: float


class Catalogo:
    """Datos de negocio en memoria. Sólo lectura: ningún mensaje los modifica."""

    def __init__(self, productos: dict[str, Producto], alias: dict[str, list[str]],
                 escalas: dict[str, list[Escala]], clientes: dict[str, Cliente],
                 historial: pd.DataFrame) -> None:
        self.productos = productos
        self.alias = alias
        self.escalas = escalas
        self.clientes = clientes
        self._historial = historial

    def producto(self, sku: str) -> Producto | None:
        return self.productos.get(sku)

    def cliente(self, cliente_id: str) -> Cliente | None:
        return self.clientes.get(cliente_id)

    def ultimo_pedido_entregado(self, cliente_id: str) -> list[tuple[str, int]]:
        """Líneas (sku, cantidad) del último pedido con estado `entregado` del cliente; [] si no hay."""
        h = self._historial
        h = h[(h["cliente_id"] == cliente_id) & (h["estado"] == "entregado")]
        if h.empty:
            return []
        ultimo = h.sort_values(["fecha_entrega", "pedido_id"]).iloc[-1]["pedido_id"]
        lineas = h[h["pedido_id"] == ultimo]
        return [(str(r.sku), int(r.cantidad)) for r in lineas.itertuples()]


def _leer(directorio: Path, nombre: str) -> pd.DataFrame:
    ruta = directorio / "datos" / f"{nombre}.parquet"
    if not ruta.exists():
        raise FileNotFoundError(f"No se encontró {ruta}. Coloque los datos publicados según el README.")
    df = pd.read_parquet(ruta)
    faltan = _COLUMNAS[nombre] - set(df.columns)
    if faltan:
        raise ValueError(f"{ruta.name}: faltan columnas {sorted(faltan)}")
    return df


def _dias(texto: str) -> tuple[int, ...]:
    dias = []
    for parte in str(texto).split(","):
        clave = sin_acentos(parte)
        if clave not in DIAS_SEMANA:
            raise ValueError(f"Día de visita desconocido: {parte!r}")
        dias.append(DIAS_SEMANA[clave])
    return tuple(sorted(set(dias)))


def cargar_catalogo(directorio: Path) -> Catalogo:
    prod = _leer(directorio, "productos")
    productos = {
        str(r.sku): Producto(
            sku=str(r.sku), nombre=str(r.nombre), marca=str(r.marca), categoria=str(r.categoria),
            presentacion=str(r.presentacion), unidad_venta=str(r.unidad_venta),
            unidades_por_empaque=int(r.unidades_por_empaque), precio=float(r.precio),
            disponible=bool(r.disponible),
            sustituto_sku=(str(r.sustituto_sku) if pd.notna(r.sustituto_sku) and r.sustituto_sku else None),
        )
        for r in prod.itertuples()
    }
    alias: dict[str, list[str]] = {}
    for r in _leer(directorio, "sinonimos").itertuples():
        if str(r.sku) in productos:
            alias.setdefault(str(r.sku), []).append(str(r.alias))
    escalas: dict[str, list[Escala]] = {}
    for r in _leer(directorio, "precios_escala").itertuples():
        escalas.setdefault(str(r.categoria), []).append(Escala(int(r.cantidad_minima), float(r.descuento_pct)))
    clientes = {
        str(r.cliente_id): Cliente(
            cliente_id=str(r.cliente_id), nombre_tienda=str(r.nombre_tienda), dias_visita=_dias(r.dias_visita),
            limite_credito=float(r.limite_credito), saldo_pendiente=float(r.saldo_pendiente),
        )
        for r in _leer(directorio, "clientes").itertuples()
    }
    historial = _leer(directorio, "historial_pedidos").copy()
    historial["fecha_entrega"] = pd.to_datetime(historial["fecha_entrega"]).dt.date
    historial["estado"] = historial["estado"].astype(str).str.strip().str.lower()
    return Catalogo(productos, alias, escalas, clientes, historial)


def fecha_iso(d: date | None) -> str | None:
    return d.isoformat() if d else None
