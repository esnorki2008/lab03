"""Reglas del negocio (politicas.md) implementadas con código determinista y probado.

Conversión de unidades, "lo de siempre", agotados y sustitutos, descuentos, redondeo, crédito, fecha de
entrega y estado. El LLM nunca calcula nada de esto.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from datetime import date, datetime, time, timedelta
from decimal import ROUND_HALF_UP, Decimal

from novadistribuidora.datos import Catalogo, Cliente, Producto, sin_acentos
from novadistribuidora.extraccion import Extraccion, Mencion

MOTIVOS = ("producto_ambiguo", "producto_no_existe", "agotado_sin_sustituto", "cantidad_no_convertible",
           "credito_excedido")
CENTAVO = Decimal("0.01")


# --------------------------------------------------------------------------- tipos de resultado
@dataclass
class Linea:
    sku: str
    cantidad: int
    precio_unitario: float
    descuento_pct: float
    subtotal: float


@dataclass
class Pendiente:
    motivo: str
    texto: str
    opciones: list[str] = field(default_factory=list)


@dataclass
class Sustitucion:
    sku_solicitado: str
    sku_entregado: str
    cantidad: int


@dataclass
class Pedido:
    estado: str
    lineas: list[Linea]
    total: float
    fecha_entrega: date | None
    sustituciones: list[Sustitucion]
    pendientes: list[Pendiente]
    motivos_revision: list[str]


# --------------------------------------------------------------------------- cálculos puntuales
def redondear(valor: Decimal) -> Decimal:
    """Redondeo a 2 decimales, mitad hacia arriba (no el redondeo bancario de Python)."""
    return valor.quantize(CENTAVO, rounding=ROUND_HALF_UP)


_EMPAQUE = ("fardo", "fardito", "caja", "cajon", "display", "quintal", "bulto", "paca", "empaque")
_SUELTAS = ("botella", "botellita", "lata", "latita", "bolsa", "bolsita", "sobre", "sobrecito", "rollo", "unidad",
            "pieza", "frasco", "bote", "barra", "paquete", "paquetito", "pachita", "envase", "pastilla", "tubo",
            "tarro", "vaso")
# medidas de peso/volumen: no son unidades de venta ni piezas => no se convierten (cantidad_no_convertible)
_MEDIDAS = ("lb", "libra", "kg", "kilo", "gramo", "g", "gr", "onza", "oz", "litro", "l", "lt", "ml", "galon")
_DOCENA = ("docena", "doc")


def _raiz(palabra: str) -> str:
    """Singular aproximado: fardos -> fardo, cajones -> cajon, libras -> libra."""
    if palabra.endswith("es") and palabra[:-2] in _EMPAQUE + _SUELTAS + _MEDIDAS:
        return palabra[:-2]
    return palabra[:-1] if palabra.endswith("s") and len(palabra) > 2 else palabra


def _tokens(texto: str) -> list[str]:
    return [_raiz(t) for t in re.findall(r"[a-zñ]+", sin_acentos(texto))]


def clasificar_unidad(palabra: str | None, unidad_llm: str, producto: Producto) -> str:
    """Unidad de la cantidad a partir de la palabra literal del cliente (regla determinista).

    - Sin palabra => `no_indicada` (= unidad de venta, política §2).
    - docena(s), aun dentro de "media docena" o "docena y media" => `docena`.
    - Medidas (libras, litros, gramos...) => `medida` (no convertible: no se adivina).
    - Palabra que describe el contenido del empaque ("bolsitas" de un display de 20 bolsitas) => `unidad` si la
      presentación dice cuántas trae la unidad de venta; si describe una sub-unidad (rollos de un paquete de un
      fardo) => `medida` (no convertible).
    - Palabra de empaque => `empaque`; pieza suelta => `unidad`; desconocida (o "cajitas") => la del modelo.
    """
    tokens = _tokens(palabra or "")
    if not tokens:
        return "no_indicada"
    presentacion = _tokens(producto.presentacion)
    numero = re.match(r"\s*(\d+)", producto.presentacion)
    venta = sin_acentos(producto.unidad_venta)
    if any(t in _DOCENA for t in tokens):
        return "docena"
    for t in tokens:
        if t in _MEDIDAS:
            return "medida"
        if t in presentacion and t != venta:
            return "unidad" if numero and int(numero.group(1)) == producto.unidades_por_empaque else "medida"
        if t in _EMPAQUE or t == venta:
            return "empaque"
        if t in _SUELTAS:
            return "unidad"
    return unidad_llm


def a_unidades_base(cantidad: float | None, unidad: str, producto: Producto) -> Decimal | None:
    """Cantidad en piezas sueltas (para sumar menciones antes de convertir). None si no es convertible."""
    upe = Decimal(producto.unidades_por_empaque)
    if cantidad is None:
        return upe  # sin cantidad => 1 unidad de venta
    cant = Decimal(str(cantidad))
    if cant < 0 or unidad == "medida":
        return None
    if unidad == "unidad":
        return cant
    if unidad == "docena":
        return cant * 12
    return cant * upe  # empaque / no_indicada


def a_unidades_de_venta(cantidad: float | None, unidad: str, producto: Producto) -> int | None:
    """Convierte la cantidad pedida a unidades de venta. None si la conversión no es exacta (no se redondea)."""
    return _base_a_venta(a_unidades_base(cantidad, unidad, producto), producto)


def _base_a_venta(base: Decimal | None, producto: Producto) -> int | None:
    if base is None or base <= 0:
        return None
    cant = base / producto.unidades_por_empaque
    if cant != cant.to_integral_value():
        return None
    return int(cant)


def descuento_pct(catalogo: Catalogo, categoria: str, cantidad: int) -> float:
    """Mayor porcentaje de la escala de la categoría cuyo mínimo alcanza la cantidad de la línea."""
    aplicables = [e.descuento_pct for e in catalogo.escalas.get(categoria, []) if cantidad >= e.cantidad_minima]
    return max(aplicables, default=0.0)


def calcular_linea(catalogo: Catalogo, producto: Producto, cantidad: int) -> Linea:
    pct = descuento_pct(catalogo, producto.categoria, cantidad)
    precio = Decimal(str(producto.precio))
    subtotal = redondear(cantidad * precio * (Decimal(100) - Decimal(str(pct))) / Decimal(100))
    return Linea(producto.sku, cantidad, float(precio), _num(pct), float(subtotal))


def fecha_entrega(recepcion: datetime, cliente: Cliente, hora_corte: str = "14:00") -> date:
    """Primera visita de la ruta posterior a la fecha de recepción (corte: se recibe al día siguiente)."""
    hh, mm = (int(x) for x in hora_corte.split(":"))
    dia = recepcion.date()
    if recepcion.time() >= time(hh, mm):
        dia += timedelta(days=1)
    for i in range(1, 8):
        candidato = dia + timedelta(days=i)
        if candidato.weekday() in cliente.dias_visita:
            return candidato
    raise ValueError(f"El cliente {cliente.cliente_id} no tiene días de visita")


def _num(x: float) -> float | int:
    return int(x) if float(x).is_integer() else float(x)


# --------------------------------------------------------------------------- armado del pedido
@dataclass
class _Solicitado:
    """Lo pedido de un sku en piezas sueltas (None = cantidad no convertible), antes de la disponibilidad."""

    base: Decimal | None
    texto: str
    de_historial: bool = False


def _opciones_validas(catalogo: Catalogo, skus: list[str]) -> list[str]:
    return sorted({s.strip().upper() for s in skus if s and s.strip().upper() in catalogo.productos})


def _resolver_sku(catalogo: Catalogo, m: Mencion) -> tuple[str | None, list[str]]:
    """(sku, opciones) validados contra el catálogo. Un sku inventado por el modelo se descarta."""
    sku = m.sku.strip().upper() if m.sku else None
    if sku and sku not in catalogo.productos:
        sku = None
    opciones = _opciones_validas(catalogo, m.opciones)
    if not sku and len(opciones) == 1:
        sku, opciones = opciones[0], []
    return sku, (opciones if not sku else [])


_VOCABULARIO_UNIDADES = set(_EMPAQUE + _SUELTAS + _MEDIDAS + _DOCENA + ("media", "medio", "y"))


_ABREV_MEDIDA = {"libra": "lb", "lb": "lb", "litro": "l", "lt": "l", "l": "l", "mililitro": "ml", "ml": "ml",
                 "gramo": "g", "gr": "g", "g": "g", "kilo": "kg", "kg": "kg", "onza": "oz", "oz": "oz"}
_NUMEROS = (r"\d+(?:[.,]\d+)?|un|una|uno|dos|tres|cuatro|cinco|seis|siete|ocho|nueve|diez|once|doce|trece|catorce|"
            r"quince|dieci\w+|veinte|veinti\w+|treinta|cuarenta|cincuenta|sesenta|setenta|ochenta|noventa|cien|"
            r"ciento|media|medio|par")


def _es_presentacion(numero: str, medida: str, producto: Producto) -> bool:
    """"3 litros" de "Kola Norte 3 L" o "5 libras" de "Azúcar 5 lb": es el tamaño del producto, no la cantidad."""
    pres = re.match(r"\s*([\d.]+)\s*([a-z]+)", sin_acentos(producto.presentacion))
    abrev = _ABREV_MEDIDA.get(_raiz(medida))
    return bool(pres and abrev and float(pres.group(1)) == float(numero)
                and _ABREV_MEDIDA.get(_raiz(pres.group(2))) == abrev)


def _medida_en_texto(m: Mencion, producto: Producto, mensajes: list[str]) -> str | None:
    """Red de seguridad: "50 libras de azúcar" aunque el modelo no haya copiado la palabra de unidad. Busca, en el
    fragmento y en los mensajes, la cantidad dicha seguida de una medida y, a continuación, una palabra del nombre
    de ESTE producto; ignora la presentación del producto ("azúcar dulzura 5 lb")."""
    if m.cantidad is None:
        return None
    numero = f"{m.cantidad:g}"
    propias = {t for t in _tokens(producto.nombre) if len(t) > 3 and t not in _VOCABULARIO_UNIDADES}
    for texto in (sin_acentos(t) for t in (m.texto, *mensajes)):
        for x in re.finditer(rf"(?<![\d.]){re.escape(numero)}\s*([a-z]+)", texto):
            if _raiz(x.group(1)) not in _MEDIDAS or _es_presentacion(numero, x.group(1), producto):
                continue
            # sólo el tramo que sigue hasta la próxima cantidad o separador ("5 libras de frijol y 5 de azúcar")
            tramo = re.split(r"\d|,|;|\by\b|\.\s", texto[x.end():x.end() + 60])[0]
            if x.group(0) in sin_acentos(m.texto) or propias & set(_tokens(tramo)):
                return x.group(1)
    return None


def _palabra_de_unidad(m: Mencion, producto: Producto, mensajes: list[str]) -> str | None:
    """Palabra de unidad depurada:
    - si el modelo no la copió pero el texto dice "<cantidad> libras/kg/litros" => esa medida (no convertible);
    - una palabra que sólo es parte del nombre del producto ("2 lavaplatos brillo") no es unidad;
    - "sobre" de "shampoo brisa sobre 10 ml" no es unidad salvo que vaya precedida de un número ("48 sobres")."""
    palabra = (m.palabra_unidad or "").strip()
    if not palabra:
        return _medida_en_texto(m, producto, mensajes)
    p = sin_acentos(palabra)
    tokens = set(_tokens(p))
    nombre = set(_tokens(f"{producto.nombre} {producto.presentacion}"))
    if tokens and tokens <= nombre and not tokens & _VOCABULARIO_UNIDADES:
        return None
    if not tokens & nombre:
        return palabra
    textos = [sin_acentos(t) for t in (m.texto, *mensajes)]
    if any(re.search(rf"\b(?:{_NUMEROS})\s*(de\s+)?{re.escape(p)}\b", t) for t in textos):
        return palabra
    return None


def armar_pedido(extraccion: Extraccion, cliente: Cliente, catalogo: Catalogo, recepcion: datetime,
                 hora_corte: str = "14:00", mensajes: list[str] | None = None) -> Pedido:
    """Convierte la extracción del LLM en el pedido, aplicando TODAS las políticas con código.

    Las menciones se procesan en orden sobre un estado por sku (en piezas sueltas): agregar suma, corregir
    reemplaza y quitar elimina; así una corrección o un "quitar" posterior también deshace pendientes previos.
    La conversión a unidades de venta (exacta o pendiente) se hace al final, con la cantidad ya acumulada.
    """
    if not extraccion.es_pedido:
        return _fuera_de_alcance()

    solicitado: dict[str, _Solicitado] = {}
    ambiguos: dict[tuple[str, ...], Pendiente] = {}
    otros: list[Pendiente] = []  # producto_no_existe, "lo de siempre" sin historial y quitar ambiguo

    def agregar_otro(p: Pendiente) -> None:
        if not any((o.motivo, o.texto.lower(), o.opciones) == (p.motivo, p.texto.lower(), p.opciones) for o in otros):
            otros.append(p)

    if extraccion.lo_de_siempre:
        anterior = catalogo.ultimo_pedido_entregado(cliente.cliente_id)
        if not anterior:
            agregar_otro(Pendiente("producto_ambiguo", "lo de siempre"))
        for sku, cantidad in anterior:
            prod = catalogo.producto(sku)
            if prod is None:
                continue
            base = Decimal(cantidad) * prod.unidades_por_empaque
            previo = solicitado.get(sku)
            if previo is not None and previo.base is not None:
                base += previo.base
            solicitado[sku] = _Solicitado(base, prod.nombre, de_historial=True)

    def quitar(sku: str | None, opciones: list[str], texto: str) -> None:
        candidatos = [sku] if sku else opciones
        if not sku and opciones:  # "2 cajas de aceite ... mejor quíteme el aceite": quita esa referencia ambigua
            for clave in [k for k in ambiguos if set(k) <= set(opciones)]:
                del ambiguos[clave]
        if not candidatos:  # "... mejor quíteme la cerveza": quita el pendiente de lo que no se vende
            palabras = {t for t in _tokens(texto) if len(t) > 3 and t not in _VOCABULARIO_UNIDADES}
            otros[:] = [o for o in otros if not (o.motivo == "producto_no_existe" and palabras & set(_tokens(o.texto)))]
        presentes = [c for c in candidatos if c in solicitado]
        # quitar el sustituto también quita el agotado de "lo de siempre" que se iba a reemplazar con él
        for c, sol in list(solicitado.items()):
            prod = catalogo.productos[c]
            if sol.de_historial and not prod.disponible and prod.sustituto_sku in candidatos and c not in presentes:
                presentes.append(c)
        if sku or len(presentes) == 1:
            for c in presentes:
                solicitado.pop(c, None)
        elif len(presentes) > 1:  # no se sabe cuál quitar: no se adivina
            agregar_otro(Pendiente("producto_ambiguo", texto, sorted(presentes)))

    for m in extraccion.menciones:
        sku, opciones = _resolver_sku(catalogo, m)
        if m.accion == "quitar" or (m.cantidad == 0 and not m.cantidad_incierta):
            quitar(sku, opciones, m.texto)
            continue
        if not m.en_catalogo or (not sku and len(opciones) < 2):
            agregar_otro(Pendiente("producto_no_existe", m.texto))
            continue
        if not sku:
            ambiguos.setdefault(tuple(opciones), Pendiente("producto_ambiguo", m.texto, list(opciones)))
            continue
        producto = catalogo.productos[sku]
        unidad = clasificar_unidad(_palabra_de_unidad(m, producto, mensajes or []), m.unidad, producto)
        # incierta sólo con un número impreciso ("2 o 3"); "y unas manías" (sin número) es 1 unidad de venta
        incierta = m.cantidad_incierta and m.cantidad is not None
        base = None if incierta else a_unidades_base(m.cantidad, unidad, producto)
        previo = solicitado.get(sku)
        if m.accion == "corregir" or previo is None:
            solicitado[sku] = _Solicitado(base, m.texto, de_historial=bool(previo and previo.de_historial))
        else:
            previo.base = None if previo.base is None or base is None else previo.base + base
            previo.texto = m.texto

    # conversión exacta a unidades de venta, disponibilidad y sustitutos
    no_convertibles: list[Pendiente] = []
    agotados: list[Pendiente] = []
    cantidades: dict[str, int] = {}
    sustituciones: list[Sustitucion] = []
    for sku, sol in solicitado.items():
        producto = catalogo.productos[sku]
        cantidad = _base_a_venta(sol.base, producto)
        if cantidad is None:
            no_convertibles.append(Pendiente("cantidad_no_convertible", sol.texto, [sku]))
            continue
        if producto.disponible:
            cantidades[sku] = cantidades.get(sku, 0) + cantidad
            continue
        sustituto = catalogo.producto(producto.sustituto_sku) if producto.sustituto_sku else None
        if sustituto and sustituto.disponible:
            cantidades[sustituto.sku] = cantidades.get(sustituto.sku, 0) + cantidad
            sustituciones.append(Sustitucion(sku, sustituto.sku, cantidad))
        else:
            agotados.append(Pendiente("agotado_sin_sustituto", producto.nombre, [sku]))
    pendientes = [*ambiguos.values(), *otros, *no_convertibles, *agotados]

    # precios, descuentos y total (todo con Decimal)
    lineas = [calcular_linea(catalogo, catalogo.productos[s], c) for s, c in cantidades.items()]
    total = redondear(sum((Decimal(str(linea.subtotal)) for linea in lineas), Decimal(0)))

    if not lineas and not pendientes:
        return _fuera_de_alcance()

    motivos = list(dict.fromkeys(p.motivo for p in pendientes))
    if lineas and Decimal(str(cliente.saldo_pendiente)) + total > Decimal(str(cliente.limite_credito)):
        motivos.append("credito_excedido")
    estado = "confirmado" if lineas and not motivos else "requiere_revision"
    return Pedido(
        estado=estado, lineas=lineas, total=float(total),
        fecha_entrega=fecha_entrega(recepcion, cliente, hora_corte),
        sustituciones=sustituciones, pendientes=pendientes, motivos_revision=motivos,
    )


def _fuera_de_alcance() -> Pedido:
    return Pedido("fuera_de_alcance", [], 0.0, None, [], [], [])
