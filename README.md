# NovaDistribuidora — Toma de pedidos por WhatsApp con LLMs

Convierte los mensajes informales que los tenderos envían por WhatsApp en **pedidos estructurados,
correctos y verificables**: líneas con precio, descuento y subtotal, total, fecha de entrega, sustituciones,
pendientes para revisión humana y un mensaje de confirmación para el cliente.

- **LangChain + OpenRouter**: el modelo sólo *interpreta* el lenguaje (salida estructurada con Pydantic).
- **Reglas de negocio en código probado**: unidades, "lo de siempre", agotados y sustitutos, descuentos,
  crédito, hora de corte, días de visita y estado. Ningún mensaje puede alterar precios ni condiciones.
- **FastAPI** con el contrato del Anexo, **MLflow** con trazas de cada solicitud y evaluaciones, y
  **Docker Compose** para levantar todo con un comando.

Decisiones y comparación de alternativas: [DECISIONES.md](DECISIONES.md). Evidencia: [evidencia/](evidencia/).

## 1. Requisitos
- Docker con Docker Compose v2.24+ (probado con Docker 29).
- Una clave de [OpenRouter](https://openrouter.ai/keys).
- (Sólo para pruebas y evaluación local) Python 3.11.

## 2. Datos publicados
Los datos **no** están en el repositorio ni en las imágenes. Coloque los archivos publicados en el GES dentro
de `raw_data/` (se monta en el contenedor en sólo lectura):

```
raw_data/
├── datos/
│   ├── productos.parquet
│   ├── sinonimos.parquet
│   ├── precios_escala.parquet
│   ├── clientes.parquet
│   └── historial_pedidos.parquet
├── ejemplos/mensajes_dev.jsonl
├── politicas.md
└── catalogo_problemas.md
```

Si el archivo publicado es un zip, basta con descomprimirlo dentro de `raw_data/` (el zip trae justamente
`datos/`, `ejemplos/`, `politicas.md` y `catalogo_problemas.md`).

## 3. Levantar el producto
```bash
cp .env.example .env          # y pegue su clave en OPENROUTER_API_KEY
docker compose up -d --build
```

| Servicio | URL |
|---|---|
| API (Swagger) | http://localhost:8000/docs |
| MLflow (trazas y evaluaciones) | http://localhost:5000 |

`.env.example` ya trae el modelo entregado (`LLM_MODEL=z-ai/glm-5.3-flash`). Si los puertos 8000/5000 están
ocupados: `API_PORT=8010 MLFLOW_PORT=5010 docker compose up -d`.

La API no espera a MLflow: si MLflow no está disponible responde igual y `GET /health` devuelve
`{"estado": "degradado", "motivo": "..."}`; cuando MLflow vuelve, el tracing se reactiva solo.

## 4. Uso
```bash
curl -s -X POST http://localhost:8000/v1/pedidos/interpretar \
  -H "Content-Type: application/json" \
  -d '{"cliente_id":"C001","fecha_hora":"2026-11-23T15:20",
       "mensajes":["Buenas, mándeme 2 fardos de kola 600, una caja de aceite","y 48 latas de energía max"]}'

curl -s http://localhost:8000/health
```

| Código | Cuándo |
|---|---|
| 200 | Pedido interpretado (`confirmado`, `requiere_revision` o `fuera_de_alcance`) |
| 404 | `cliente_id` inexistente |
| 422 | Solicitud inválida (campos faltantes, `mensajes` vacío, fecha mal formada, JSON inválido); el campo `mensaje` explica el motivo |
| 503 | El modelo de lenguaje no respondió tras los reintentos |

Cada solicitud deja una traza en MLflow (experimento `novadistribuidora-pedidos`) con los spans
`interpretar_pedido → extraer_menciones → ChatOpenAI → aplicar_politicas → redactar_mensaje`, la entrada, la
salida, los tokens, el costo en USD y la latencia.

## 5. Reproducir la evaluación y la comparación
Con el producto levantado (MLflow en `:5000`):

```bash
python -m venv .venv && . .venv/bin/activate      # Windows: .venv\Scripts\activate
pip install -r requirements/dev.txt

# evaluación del modelo entregado (84 casos publicados + 57 propios), con juez LLM del mensaje al cliente
python scripts/evaluar.py --juez --alternativas z-ai/glm-5.3-flash:detallada

# comparación de alternativas (modelos y variantes de instrucciones), con tope de gasto
python scripts/evaluar.py --juez --max-usd 1.5 --alternativas \
  z-ai/glm-5.3-flash:detallada z-ai/glm-5.3-flash:basica anthropic/claude-haiku-5.5:detallada tencent/hy4-flash:detallada

# resiliencia: detiene MLflow, verifica que la API siga respondiendo, 422/404, y que se recupere
python scripts/prueba_resiliencia.py
```

Los resultados quedan en MLflow (experimento `novadistribuidora-evaluacion`, un run por alternativa con sus
trazas y calificaciones) y en `evidencia/comparacion/*.json`. Las respuestas del LLM se guardan en
`.tmp/cache_llm`, así que repetir la evaluación no vuelve a gastar.

Casos propios: `evaluacion/casos_propios.jsonl` (mismo formato que `mensajes_dev.jsonl`), generados con
`python scripts/generar_casos_propios.py` a partir de interpretaciones escritas a mano.

## 6. Pruebas y desarrollo
```bash
pip install -r requirements/dev.txt
pytest -q                       # no llaman al modelo ni a MLflow (catálogo sintético + extractor falso)
ruff check src tests scripts
```

## 7. Estructura
```
src/novadistribuidora/
  extraccion.py     esquema de la salida estructurada del LLM
  prompts.py        instrucciones (variantes detallada / basica) + catálogo sin precios
  llm.py            extractor LangChain + OpenRouter (caché, costo, tokens)
  reglas.py         políticas del negocio (código determinista)
  mensaje.py        confirmación al cliente (plantilla)
  servicio.py       caso de uso: extraer → reglas → mensaje, con spans de MLflow
  observabilidad.py MLflow opcional (vigilancia de salud, tracing on/off)
  schemas.py        contrato del Anexo (Pydantic)
  calificacion.py   calificadores con código
  api/              FastAPI (sólo HTTP)
config/params.yaml  hora de corte, variante de prompt, límites de solicitud
evaluacion/         casos propios
scripts/            evaluación/comparación, resiliencia, generación de casos
tests/              pruebas sin servicios externos
docker/             imágenes de la API y de MLflow
evidencia/          comparación, resiliencia y capturas de MLflow
```
