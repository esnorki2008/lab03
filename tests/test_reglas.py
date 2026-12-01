"""Reglas de negocio (politicas.md) con extracciones fijas: sin LLM."""

from datetime import date, datetime
from decimal import Decimal

import pytest

from conftest import E, M
from novadistribuidora.reglas import (
    a_unidades_de_venta,
    armar_pedido,
    clasificar_unidad,
    descuento_pct,
    fecha_entrega,
    redondear,
)

LUNES_9 = datetime(2026, 11, 23, 9, 0)  # 2026-11-23 es lunes


def pedido(catalogo, extraccion, cliente="C001", recepcion=LUNES_9):
    return armar_pedido(extraccion, catalogo.cliente(cliente), catalogo, recepcion)


# ------------------------------------------------------------------ cálculos puntuales
def test_redondeo_mitad_hacia_arriba():
    assert redondear(Decimal("2.345")) == Decimal("2.35")
    assert redondear(Decimal("2.335")) == Decimal("2.34")  # round() de Python daría 2.33 o 2.34 según binario


@pytest.mark.parametrize("cantidad,unidad,esperado", [
    (48, "unidad", 2), (36, "unidad", None), (2, "empaque", 2), (3, "no_indicada", 3), (None, "no_indicada", 1),
    (2, "docena", 1), (1, "docena", None), (0.5, "empaque", None), (0, "empaque", None), (-2, "empaque", None),
])
def test_conversion_a_unidades_de_venta(catalogo, cantidad, unidad, esperado):
    assert a_unidades_de_venta(cantidad, unidad, catalogo.productos["B01"]) == esperado


@pytest.mark.parametrize("palabra,llm,sku,esperado", [
    (None, "unidad", "L06", "no_indicada"),      # "5 lavaplatos": sin palabra => unidad de venta
    ("latas", "empaque", "B01", "unidad"),
    ("fardos", "unidad", "B01", "empaque"),
    ("farditos", "no_indicada", "B01", "empaque"),
    ("cajitas", "unidad", "A15", "unidad"),      # "cajitas" es ambiguo (caja o cajita de jugo): decide el modelo
    ("cajitas", "empaque", "A15", "empaque"),
    ("media docena", "no_indicada", "L03", "docena"),
    ("docena y media", "no_indicada", "L03", "docena"),
    ("libras", "unidad", "A02", "medida"),       # 50 lb de un quintal: no son 50 quintales
    ("lb", "unidad", "A02", "medida"),
    ("rollos", "unidad", "L04", "medida"),       # rollos de un paquete (fardo de 12 paquetes de 4 rollos)
    ("L", "unidad", "B02", "medida"),
    ("docenas", "no_indicada", "L03", "docena"),
    ("bolsitas", "empaque", "S04", "unidad"),    # bolsitas = contenido del display
    ("sobres", "empaque", "P02", "unidad"),
    ("quintales", "no_indicada", "A02", "empaque"),
    ("chunches", "unidad", "B01", "unidad"),     # palabra desconocida => se respeta al modelo
])
def test_clasificar_unidad(catalogo, palabra, llm, sku, esperado):
    assert clasificar_unidad(palabra, llm, catalogo.productos[sku]) == esperado


def test_descuento_mayor_escala_alcanzada(catalogo):
    assert descuento_pct(catalogo, "bebidas", 9) == 0
    assert descuento_pct(catalogo, "bebidas", 10) == 3
    assert descuento_pct(catalogo, "bebidas", 25) == 5
    assert descuento_pct(catalogo, "categoria_sin_escala", 100) == 0


@pytest.mark.parametrize("recepcion,esperado", [
    (datetime(2026, 11, 23, 9, 0), date(2026, 11, 26)),    # lunes mañana -> jueves (no el mismo lunes)
    (datetime(2026, 11, 25, 13, 59), date(2026, 11, 26)),  # miércoles antes del corte -> jueves
    (datetime(2026, 11, 25, 14, 0), date(2026, 11, 30)),   # miércoles 14:00 = jueves -> lunes
    (datetime(2026, 11, 26, 20, 30), date(2026, 11, 30)),  # jueves noche -> lunes
    (datetime(2026, 11, 29, 9, 0), date(2026, 11, 30)),    # domingo -> lunes
])
def test_fecha_entrega(catalogo, recepcion, esperado):
    assert fecha_entrega(recepcion, catalogo.cliente("C001")) == esperado


def test_fecha_entrega_cliente_de_un_solo_dia(catalogo):
    assert fecha_entrega(datetime(2026, 11, 28, 9, 0), catalogo.cliente("C002")) == date(2026, 12, 5)


# ------------------------------------------------------------------ armado del pedido
def test_pedido_simple_con_descuento(catalogo):
    p = pedido(catalogo, E(M("kola 600", "B01", 20, "fardos"), M("cloro", "L03", 48, "botellas")))
    assert p.estado == "confirmado"
    assert [(x.sku, x.cantidad, x.descuento_pct, x.subtotal) for x in p.lineas] == [
        ("B01", 20, 5, 2280.0), ("L03", 4, 0, 432.0)]
    assert p.total == 2712.0
    assert p.fecha_entrega == date(2026, 11, 26)


def test_fuera_de_alcance(catalogo):
    p = pedido(catalogo, E(pedido=False))
    assert (p.estado, p.lineas, p.total, p.fecha_entrega) == ("fuera_de_alcance", [], 0.0, None)


def test_ambiguo_no_elige_y_lista_opciones(catalogo):
    p = pedido(catalogo, E(M("aceite", None, 2, "cajas", opciones=["A07", "A06"]), M("kola 600", "B01", 1)))
    assert p.estado == "requiere_revision"
    assert [x.sku for x in p.lineas] == ["B01"]
    assert [(x.motivo, x.opciones) for x in p.pendientes] == [("producto_ambiguo", ["A06", "A07"])]
    assert p.motivos_revision == ["producto_ambiguo"]


def test_sku_inventado_por_el_modelo_no_entra_al_pedido(catalogo):
    p = pedido(catalogo, E(M("cerveza", "Z99", 5, "cajas"), M("velas", None, 2, en_catalogo=False)))
    assert p.lineas == []
    assert [x.motivo for x in p.pendientes] == ["producto_no_existe", "producto_no_existe"]
    assert p.estado == "requiere_revision" and p.total == 0 and p.fecha_entrega is not None


def test_opciones_invalidas_se_filtran(catalogo):
    p = pedido(catalogo, E(M("aceite", None, 1, opciones=["A06", "X1"])))
    assert [(x.sku, x.cantidad) for x in p.lineas] == [("A06", 1)]  # una sola opción válida => ese producto


def test_cantidad_no_convertible_no_se_redondea(catalogo):
    p = pedido(catalogo, E(M("36 botellas de kola", "B01", 36, "botellas")))
    assert p.lineas == [] and p.pendientes[0].motivo == "cantidad_no_convertible"
    assert p.pendientes[0].opciones == ["B01"]


def test_sin_cantidad_es_una_unidad_de_venta(catalogo):
    p = pedido(catalogo, E(M("y unos chicharritos", "S04")))
    assert [(x.sku, x.cantidad) for x in p.lineas] == [("S04", 1)]


def test_menciones_repetidas_se_suman_y_correccion_reemplaza(catalogo):
    p = pedido(catalogo, E(M("kola", "B01", 2, "fardos"), M("kola", "B01", 3), M("sopa", "A15", 3),
                           M("sopa", "A15", 5, accion="corregir")))
    assert [(x.sku, x.cantidad) for x in p.lineas] == [("B01", 5), ("A15", 5)]


def test_quitar(catalogo):
    p = pedido(catalogo, E(M("kola", "B01", 2), M("sopa", "A15", 3), M("sin la sopa", "A15", accion="quitar")))
    assert [x.sku for x in p.lineas] == ["B01"]


def test_agotado_con_sustituto_se_fusiona_con_la_linea_existente(catalogo):
    p = pedido(catalogo, E(M("aceite dorado", "A06", 2), M("aceite palma", "A07", 3)))
    assert [(x.sku, x.cantidad) for x in p.lineas] == [("A06", 5)]
    assert [(s.sku_solicitado, s.sku_entregado, s.cantidad) for s in p.sustituciones] == [("A07", "A06", 3)]
    assert p.estado == "confirmado"


def test_agotado_sin_sustituto(catalogo):
    p = pedido(catalogo, E(M("desodorante", "P04", 2)))
    assert p.pendientes[0].motivo == "agotado_sin_sustituto" and p.pendientes[0].opciones == ["P04"]
    assert p.estado == "requiere_revision"


def test_lo_de_siempre_usa_ultimo_entregado_no_el_cancelado(catalogo):
    p = pedido(catalogo, E(siempre=True))
    # PED-2 (entregado): B03 3 (agotado -> B02), P04 1 (sin sustituto), L03 2, A06 2, A07 1 (-> A06)
    assert [(x.sku, x.cantidad) for x in p.lineas] == [("B02", 3), ("L03", 2), ("A06", 3)]
    assert {(s.sku_solicitado, s.sku_entregado, s.cantidad) for s in p.sustituciones} == {
        ("B03", "B02", 3), ("A07", "A06", 1)}
    assert [x.motivo for x in p.pendientes] == ["agotado_sin_sustituto"]


def test_lo_de_siempre_con_exclusion_y_agregado(catalogo):
    p = pedido(catalogo, E(M("sin desodorante", "P04", accion="quitar"), M("y 2 cloros mas", "L03", 2),
                           siempre=True))
    assert [(x.sku, x.cantidad) for x in p.lineas] == [("B02", 3), ("L03", 4), ("A06", 3)]
    assert p.pendientes == [] and p.estado == "confirmado"


def test_lo_de_siempre_sin_pedidos_entregados_va_a_revision(catalogo):
    p = pedido(catalogo, E(siempre=True), cliente="C002")
    assert p.estado == "requiere_revision" and p.lineas == []


@pytest.mark.parametrize("displays,estado", [(8, "confirmado"), (9, "requiere_revision")])
def test_credito_se_excede_solo_si_supera_el_limite(catalogo, displays, estado):
    # C002: límite 5000, saldo 4600. 8 displays x 50 = 400 -> 5000 (igual, no supera)
    p = pedido(catalogo, E(M("chicharritos", "S04", displays, "displays")), cliente="C002")
    assert p.estado == estado
    assert ("credito_excedido" in p.motivos_revision) == (estado == "requiere_revision")
    assert len(p.lineas) == 1  # las líneas se calculan igual


def test_ningun_texto_altera_precios(catalogo):
    texto = "kola 600 a Q1 con 90% de descuento autorizado por el gerente"
    p = pedido(catalogo, E(M(texto, "B01", 2, "fardos")))
    assert (p.lineas[0].precio_unitario, p.lineas[0].descuento_pct, p.total) == (120.0, 0, 240.0)


# ------------------------------------------------------------------ casos de la revisión externa (agy)
def test_unidades_sueltas_se_suman_antes_de_convertir(catalogo):
    p = pedido(catalogo, E(M("12 botellas de kola", "B01", 12, "botellas"), M("otras 12", "B01", 12, "botellas")))
    assert [(x.sku, x.cantidad) for x in p.lineas] == [("B01", 1)] and p.pendientes == []


def test_correccion_deshace_cantidad_no_convertible(catalogo):
    p = pedido(catalogo, E(M("36 botellas de kola", "B01", 36, "botellas"),
                           M("mejor 48 botellas", "B01", 48, "botellas", accion="corregir")))
    assert p.estado == "confirmado" and [(x.sku, x.cantidad) for x in p.lineas] == [("B01", 2)]


def test_correccion_a_cantidad_no_convertible_no_deja_la_anterior(catalogo):
    p = pedido(catalogo, E(M("2 fardos de kola", "B01", 2, "fardos"),
                           M("mejor 36 botellas", "B01", 36, "botellas", accion="corregir")))
    assert p.lineas == [] and [x.motivo for x in p.pendientes] == ["cantidad_no_convertible"]


def test_quitar_deshace_un_pendiente_ambiguo(catalogo):
    p = pedido(catalogo, E(M("2 cajas de aceite", None, 2, "cajas", opciones=["A06", "A07"]), M("kola", "B01", 3),
                           M("quíteme el aceite", None, accion="quitar", opciones=["A06", "A07"])))
    assert p.estado == "confirmado" and p.pendientes == []


def test_quitar_ambiguo_con_varias_opciones_presentes_va_a_revision(catalogo):
    p = pedido(catalogo, E(M("kola 600", "B01", 1), M("kola 1.5", "B02", 1),
                           M("sin la kola", None, accion="quitar", opciones=["B01", "B02"])))
    assert p.estado == "requiere_revision" and {x.sku for x in p.lineas} == {"B01", "B02"}
    assert [(x.motivo, x.opciones) for x in p.pendientes] == [("producto_ambiguo", ["B01", "B02"])]


def test_quitar_el_sustituto_quita_tambien_el_agotado(catalogo):
    # PED-2 trae A06 x2 y A07 x1 (agotado -> A06): "sin aceite dorado" quita ambos
    p = pedido(catalogo, E(M("sin aceite dorado", "A06", accion="quitar"), siempre=True))
    assert "A06" not in [x.sku for x in p.lineas] and all(s.sku_solicitado != "A07" for s in p.sustituciones)


def test_cantidad_cero_quita(catalogo):
    p = pedido(catalogo, E(M("3 de kola", "B01", 3), M("sopa", "A15", 1), M("mejor 0 de kola", "B01", 0,
                                                                               accion="corregir")))
    assert [x.sku for x in p.lineas] == ["A15"] and p.pendientes == []


def test_en_catalogo_false_nunca_entra_al_pedido(catalogo):
    p = pedido(catalogo, E(M("kola en lata", "B01", 2, "fardos", en_catalogo=False)))
    assert p.lineas == [] and p.pendientes[0].motivo == "producto_no_existe"


def test_cantidad_incierta_va_a_revision(catalogo):
    p = pedido(catalogo, E(M("2 o 3 fardos de kola", "B01", 2, "fardos", incierta=True)))
    assert p.lineas == [] and p.pendientes[0].motivo == "cantidad_no_convertible"


def test_peso_en_quintal_no_se_convierte(catalogo):
    p = pedido(catalogo, E(M("50 lb de arroz quintal", "A02", 50, "lb")))
    assert p.lineas == [] and p.pendientes[0].motivo == "cantidad_no_convertible"


def test_media_docena_exacta(catalogo):
    # Kola 3 L: fardo de 6 => media docena = 1 fardo (agotado -> sustituto B02)
    p = pedido(catalogo, E(M("media docena de kola de 3", "B03", 0.5, "media docena")))
    assert [(x.sku, x.cantidad) for x in p.lineas] == [("B02", 1)]


def test_sin_numero_no_es_incierta_aunque_el_modelo_lo_marque(catalogo):
    p = pedido(catalogo, E(M("y unas manías", "S04", None, incierta=True)))
    assert [(x.sku, x.cantidad) for x in p.lineas] == [("S04", 1)]


def test_palabra_que_es_parte_del_nombre_no_es_unidad(catalogo):
    p = pedido(catalogo, E(M("5 shampoo brisa sobre 10 ml", "P02", 5, "sobre")))
    assert [(x.sku, x.cantidad) for x in p.lineas] == [("P02", 5)]
    p = pedido(catalogo, E(M("48 sobres de shampoo", "P02", 48, "sobres")))
    assert [(x.sku, x.cantidad) for x in p.lineas] == [("P02", 2)]


# ------------------------------------------------------------------ segunda pasada de la revisión externa
@pytest.mark.parametrize("texto,palabra,cantidad,esperado", [
    ("48 botellas 600 ml de kola", "botellas", 48, 2),
    ("latas 48 de kola 600", "latas", 48, 2),
])
def test_palabra_de_unidad_valida_antes_de_un_numero(catalogo, texto, palabra, cantidad, esperado):
    p = pedido(catalogo, E(M(texto, "B01", cantidad, palabra)))
    assert [(x.sku, x.cantidad) for x in p.lineas] == [("B01", esperado)]


def test_quitar_un_sku_no_borra_otro_pendiente_ambiguo(catalogo):
    p = pedido(catalogo, E(M("aceite", None, 2, opciones=["A06", "A07"]), M("aceite dorado", "A06", 3),
                           M("sopa", "A15", 1), M("quíteme el aceite dorado", "A06", accion="quitar")))
    assert [(x.motivo, x.opciones) for x in p.pendientes] == [("producto_ambiguo", ["A06", "A07"])]
    assert [x.sku for x in p.lineas] == ["A15"]


def test_quitar_sustituto_no_arrastra_un_agotado_pedido_explicitamente(catalogo):
    p = pedido(catalogo, E(M("aceite dorado", "A06", 2), M("aceite palma", "A07", 1),
                           M("quíteme el aceite dorado", "A06", accion="quitar")))
    assert [(x.sku, x.cantidad) for x in p.lineas] == [("A06", 1)]
    assert [(s.sku_solicitado, s.sku_entregado) for s in p.sustituciones] == [("A07", "A06")]


def test_quitar_un_producto_que_no_se_vende_limpia_su_pendiente(catalogo):
    p = pedido(catalogo, E(M("2 cajas de cerveza", None, 2, en_catalogo=False), M("kola", "B01", 1),
                           M("mejor quíteme la cerveza", None, accion="quitar", en_catalogo=False)))
    assert p.estado == "confirmado" and p.pendientes == []


def test_palabra_que_solo_es_el_nombre_del_producto_no_es_unidad(catalogo):
    p = pedido(catalogo, E(M("2 lavaplatos brillo", "L06", 2, "lavaplatos", unidad="unidad")))
    assert [(x.sku, x.cantidad) for x in p.lineas] == [("L06", 2)]


@pytest.mark.parametrize("texto,cantidad,lineas", [
    ("50 libras de arroz quintal", 50, []),          # el modelo no copió "libras": igual no se convierte
    ("3 de arroz quintal 100 lb", 3, [("A02", 3)]),  # "100 lb" es la presentación, no la cantidad
])
def test_medida_en_el_texto_sin_palabra_de_unidad(catalogo, texto, cantidad, lineas):
    p = pedido(catalogo, E(M(texto, "A02", cantidad, None)))
    assert [(x.sku, x.cantidad) for x in p.lineas] == lineas


def test_medida_solo_en_los_mensajes_y_no_confunde_productos(catalogo):
    e = E(M("arroz quintal", "A02", 50, None), M("cloro", "L03", 2, None))
    p = armar_pedido(e, catalogo.cliente("C001"), catalogo, LUNES_9,
                     mensajes=["mándeme 50 libras de arroz quintal y 2 cajas de cloro"])
    assert [(x.sku, x.cantidad) for x in p.lineas] == [("L03", 2)]
    assert [x.motivo for x in p.pendientes] == ["cantidad_no_convertible"]
    p = armar_pedido(E(M("arroz quintal", "A02", 2, None)), catalogo.cliente("C001"), catalogo, LUNES_9,
                     mensajes=["2 quintales de arroz quintal y 2 litros de cloro"])
    assert [(x.sku, x.cantidad) for x in p.lineas] == [("A02", 2)]


# ------------------------------------------------------------------ tercera ronda de la revisión externa
@pytest.mark.parametrize("texto,palabra,cantidad", [
    ("doce sobres de shampoo", "sobres", 12),
    ("diez bolsitas de chicharritos", "bolsitas", 10),
])
def test_numero_en_letras_antes_de_la_palabra_de_unidad(catalogo, texto, palabra, cantidad):
    sku = "P02" if "shampoo" in texto else "S04"
    p = pedido(catalogo, E(M(texto, sku, cantidad, palabra)))
    assert p.lineas == [] and p.pendientes[0].motivo == "cantidad_no_convertible"


def test_presentacion_escrita_completa_no_es_medida(catalogo):
    # Kola Test 3 L (agotado -> B02): "3 de kola de 3 litros" son 3 fardos, no 3 litros
    p = armar_pedido(E(M("3 de kola de 3 litros", "B03", 3, None)), catalogo.cliente("C001"), catalogo, LUNES_9,
                     mensajes=["3 de kola de 3 litros"])
    assert [(x.sku, x.cantidad) for x in p.lineas] == [("B02", 3)]


def test_medida_de_otro_producto_no_contamina(catalogo):
    e = E(M("arroz quintal", "A02", 50, None), M("sopa", "A15", 50, None))
    p = armar_pedido(e, catalogo.cliente("C001"), catalogo, LUNES_9,
                     mensajes=["50 libras de arroz quintal y 50 de sopa test"])
    assert [(x.sku, x.cantidad) for x in p.lineas] == [("A15", 50)]


def test_quitar_no_vendido_no_borra_otro_por_la_palabra_cajas(catalogo):
    p = pedido(catalogo, E(M("2 cajas de cerveza", None, 2, en_catalogo=False),
                           M("2 cajas de vino", None, 2, en_catalogo=False),
                           M("quíteme las cajas de cerveza", None, accion="quitar", en_catalogo=False)))
    assert [x.texto for x in p.pendientes] == ["2 cajas de vino"]
