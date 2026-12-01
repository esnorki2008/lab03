"""Contrato HTTP del Anexo con un extractor falso (sin LLM) y sin MLflow."""

import contextlib

import pytest
from fastapi.testclient import TestClient

from conftest import E, ExtractorFalso, M
from novadistribuidora.api.app import Componentes, create_app
from novadistribuidora.observabilidad import Observabilidad, _SpanNulo
from novadistribuidora.servicio import ServicioPedidos

MENSAJES = ["Buenas, mándeme 2 fardos de kola 600, una caja de aceite", "y 48 latas de energía max"]
EXTRACCION = E(M("kola 600", "B01", 2, "fardos"), M("una caja de aceite", None, 1, "caja", opciones=["A06", "A07"]),
               M("48 latas de kola 1.5", "B02", 48, "latas"))


class ObsFalsa(Observabilidad):
    def __init__(self, disponible: bool) -> None:
        super().__init__("http://mlflow-falso:5000", "x")
        self.disponible = disponible
        self.motivo = None if disponible else "MLflow no disponible (simulado)"

    def iniciar(self) -> None: ...
    def detener(self) -> None: ...
    def revisar_si_vieja(self, max_edad_s: float = 2.0) -> bool:
        return self.disponible

    @contextlib.contextmanager
    def span(self, nombre, tipo="CHAIN", entradas=None):  # nunca toca MLflow en las pruebas
        yield _SpanNulo()

    def etiquetar_traza(self, tags) -> None: ...


def cliente_http(catalogo, extractor=None, mlflow_ok=True, llm_ok=True) -> TestClient:
    extractor = extractor or ExtractorFalso({" | ".join(MENSAJES): EXTRACCION})
    obs = ObsFalsa(mlflow_ok)

    def fabrica():
        return Componentes(ServicioPedidos(catalogo, extractor, obs), obs, llm_ok, "falso")

    return TestClient(create_app(fabrica))


@pytest.fixture
def http(catalogo):
    with cliente_http(catalogo) as c:
        yield c


def solicitud(**cambios):
    base = {"cliente_id": "C001", "fecha_hora": "2026-11-23T15:20", "mensajes": MENSAJES}
    base.update(cambios)
    return base


def test_interpretar_cumple_el_contrato(http):
    r = http.post("/v1/pedidos/interpretar", json=solicitud())
    assert r.status_code == 200
    body = r.json()
    assert set(body) == {"cliente_id", "estado", "lineas", "total", "fecha_entrega", "sustituciones", "pendientes",
                         "motivos_revision", "mensaje_cliente"}
    assert body["estado"] == "requiere_revision"
    assert body["lineas"] == [
        {"sku": "B01", "cantidad": 2, "precio_unitario": 120.0, "descuento_pct": 0, "subtotal": 240.0},
        {"sku": "B02", "cantidad": 4, "precio_unitario": 144.0, "descuento_pct": 0, "subtotal": 576.0},
    ]
    assert body["total"] == 816.0
    assert body["fecha_entrega"] == "2026-11-26"
    assert body["pendientes"] == [{"motivo": "producto_ambiguo", "texto": "una caja de aceite",
                                   "opciones": ["A06", "A07"]}]
    assert body["motivos_revision"] == ["producto_ambiguo"]
    assert "asesor" in body["mensaje_cliente"] and "jueves 26 de noviembre" in body["mensaje_cliente"]


def test_fuera_de_alcance(http):
    r = http.post("/v1/pedidos/interpretar", json=solicitud(mensajes=["¿A qué hora pasa el camión?"]))
    assert r.status_code == 200
    b = r.json()
    assert (b["estado"], b["lineas"], b["total"], b["fecha_entrega"]) == ("fuera_de_alcance", [], 0, None)


def test_cliente_inexistente_404_sin_llamar_al_modelo(catalogo):
    ext = ExtractorFalso()
    with cliente_http(catalogo, ext) as c:
        r = c.post("/v1/pedidos/interpretar", json=solicitud(cliente_id="C999"))
    assert r.status_code == 404 and "C999" in r.json()["mensaje"]
    assert ext.llamadas == 0


@pytest.mark.parametrize("cuerpo,pista", [
    ({"fecha_hora": "2026-11-23T15:20", "mensajes": ["hola"]}, "cliente_id"),
    ({"cliente_id": "C001", "mensajes": ["hola"]}, "fecha_hora"),
    ({"cliente_id": "C001", "fecha_hora": "2026-11-23T15:20"}, "mensajes"),
    (solicitud(mensajes=[]), "mensajes"),
    (solicitud(mensajes=["   "]), "mensajes"),
    (solicitud(mensajes="hola"), "mensajes"),
    (solicitud(mensajes=[1, 2]), "mensajes"),
    (solicitud(fecha_hora="23/11/2026 15:20"), "fecha_hora"),
    (solicitud(fecha_hora="2026-11-23"), "fecha_hora"),
    (solicitud(fecha_hora="2026-02-30T10:00"), "fecha_hora"),
    (solicitud(fecha_hora="2026-11-23T25:00"), "fecha_hora"),
    (solicitud(cliente_id=""), "cliente_id"),
])
def test_solicitudes_invalidas_422_con_motivo(http, cuerpo, pista):
    r = http.post("/v1/pedidos/interpretar", json=cuerpo)
    assert r.status_code == 422
    assert pista in r.json()["mensaje"]


def test_cuerpo_que_no_es_json_422(http):
    r = http.post("/v1/pedidos/interpretar", content=b"{no es json", headers={"Content-Type": "application/json"})
    assert r.status_code == 422 and r.json()["mensaje"].startswith("Solicitud inválida")


def test_cuerpo_no_utf8_422(http):
    r = http.post("/v1/pedidos/interpretar", content=b'{"cliente_id":"C001","mensajes":["\xe1"]}',
                  headers={"Content-Type": "application/json"})
    assert r.status_code == 422


def test_ruta_inexistente_404(http):
    assert http.get("/no-existe").status_code == 404


def test_modelo_caido_503(catalogo):
    with cliente_http(catalogo, ExtractorFalso(falla=True)) as c:
        r = c.post("/v1/pedidos/interpretar", json=solicitud())
    assert r.status_code == 503


def test_health_ok(http):
    r = http.get("/health")
    assert r.status_code == 200 and r.json()["estado"] == "ok"


def test_health_degradado_sin_mlflow_y_el_servicio_sigue_respondiendo(catalogo):
    with cliente_http(catalogo, mlflow_ok=False) as c:
        h = c.get("/health")
        assert h.status_code == 200
        assert h.json()["estado"] == "degradado" and "MLflow" in h.json()["motivo"]
        assert c.post("/v1/pedidos/interpretar", json=solicitud()).status_code == 200


def test_health_degradado_sin_clave_del_llm(catalogo):
    with cliente_http(catalogo, llm_ok=False) as c:
        assert c.get("/health").json()["estado"] == "degradado"


def test_observabilidad_real_detecta_mlflow_caido():
    obs = Observabilidad("http://127.0.0.1:9", "x", timeout_s=0.5)  # puerto cerrado
    assert obs.revisar() is False and obs.disponible is False and "MLflow" in obs.motivo
    with obs.span("prueba") as s:  # sin MLflow los spans son nulos y no fallan
        s.set_outputs({"ok": True})


def test_health_detecta_mlflow_caido_sin_esperar_al_vigilante():
    obs = Observabilidad("http://127.0.0.1:9", "x", intervalo_s=3600, timeout_s=0.5)
    obs.disponible = True  # el vigilante aún no se enteró
    obs._ultima_revision = 0.0
    assert obs.revisar_si_vieja() is False and obs.disponible is False


@pytest.mark.parametrize("fecha", ["2026-1-5T9:5", "2026-11-23T15:20:00", "2026-11-23 15:20"])
def test_fecha_fuera_del_formato_exacto_422(http, fecha):
    assert http.post("/v1/pedidos/interpretar", json=solicitud(fecha_hora=fecha)).status_code == 422


def test_mensaje_demasiado_largo_422(http):
    assert http.post("/v1/pedidos/interpretar", json=solicitud(mensajes=[" " * 5000 + "hola"])).status_code == 422


def test_sondeo_de_salud_tiene_limite_de_tiempo_real(monkeypatch):
    import time as _time

    from novadistribuidora import observabilidad as o

    def lento(*_a, **_k):
        _time.sleep(5)

    monkeypatch.setattr(o.urllib.request, "urlopen", lento)
    obs = Observabilidad("http://mlflow:5000", "x", timeout_s=0.5)
    inicio = _time.perf_counter()
    assert obs.revisar() is False
    assert _time.perf_counter() - inicio < 1.5
