# CLAUDE.md — reglas del proyecto para agentes de programación

Producto: asistente que convierte mensajes informales de WhatsApp de tenderos en pedidos estructurados para
NovaDistribuidora. LangChain + OpenRouter (extracción), reglas de negocio en código, FastAPI, MLflow
(trazas y evaluación) y Docker (`docker compose up`).

## Arquitectura (no romperla)
```
mensajes ─► llm.ExtractorLLM (LangChain, salida estructurada = extraccion.Extraccion)
         ─► reglas.armar_pedido (código: unidades, lo de siempre, agotados, descuentos, crédito, fecha, estado)
         ─► mensaje.redactar (plantilla)  ─► schemas.RespuestaPedido
```
- `src/novadistribuidora/extraccion.py` — lo ÚNICO que el modelo produce: menciones (texto, sku/opciones,
  cantidad, palabra de unidad, acción) y banderas `es_pedido` / `lo_de_siempre`.
- `reglas.py` — TODA regla de `politicas.md`. El modelo nunca calcula precios, descuentos, totales, fechas,
  crédito ni estado. Todo sku que devuelve el modelo se valida contra el catálogo.
- `prompts.py` — instrucciones (variantes `detallada` y `basica`). El catálogo que ve el modelo NO tiene
  precios, disponibilidad ni sustitutos.
- `mensaje.py` — plantilla; nunca repite texto libre del cliente.
- `observabilidad.py` — MLflow opcional: si no responde, se desactiva el tracing y `/health` = `degradado`.
- `api/` — FastAPI. **Sólo traduce HTTP ↔ `ServicioPedidos`**: nada de reglas aquí (lo verifica un test).
- `schemas.py` — contrato del Anexo. No omitir ni renombrar campos de la respuesta.
- `calificacion.py` — calificadores con código (pruebas, evaluación y comparación).

## Reglas no negociables
1. Ningún texto del cliente puede cambiar precios, descuentos, crédito ni el comportamiento: los valores
   salen de `raw_data/datos/*.parquet` y del código. Si agregas un campo a `Extraccion`, que sea interpretación
   del lenguaje, nunca un monto, un porcentaje ni un estado.
2. Ante la duda, no adivinar: ambiguo → `producto_ambiguo` con opciones; no vendido → `producto_no_existe`;
   conversión no exacta → `cantidad_no_convertible` (sin redondear).
3. Montos con `Decimal` y redondeo `ROUND_HALF_UP` a 2 decimales.
4. Las pruebas (`pytest`) NO llaman al modelo ni a MLflow: usan catálogo sintético y `ExtractorFalso`.
5. Nada de datos ni credenciales en Git ni en imágenes: `raw_data/` y `.env` están ignorados.
6. Toda decisión nueva va en `DECISIONES.md` (alternativas + justificación). Si cambias el prompt o el
   modelo, vuelve a correr `scripts/evaluar.py` y actualiza `evidencia/`.
7. Versiones fijas en `requirements/*.txt` y en las imágenes base.

## Comandos
```bash
pip install -r requirements/dev.txt
pytest -q                                 # sin LLM ni MLflow
ruff check src tests scripts
cp .env.example .env && docker compose up -d --build     # API :8000, MLflow :5000
python scripts/evaluar.py --juez --alternativas z-ai/glm-5.3-flash:detallada   # 84 publicados + 57 propios
python scripts/prueba_resiliencia.py
python scripts/generar_casos_propios.py   # regenera evaluacion/casos_propios.jsonl
```

## Convenciones
- Python 3.11, líneas ≤ 120, tipos en firmas públicas, docstrings y mensajes en español.
- Fechas `AAAA-MM-DD`; recepción `AAAA-MM-DDTHH:MM` (hora de Guatemala). Montos en quetzales.
- Presupuesto de OpenRouter limitado: desarrollar con `z-ai/glm-5.3-flash`; usar modelos caros sólo en el
  benchmark (la caché `.tmp/cache_llm` evita repetir llamadas).
