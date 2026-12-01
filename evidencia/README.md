# Evidencia de funcionamiento

| Archivo | Qué muestra | Cómo se reproduce |
|---|---|---|
| `comparacion/resumen.md` / `resumen.json` | Comparación de alternativas (modelos e instrucciones) en calidad, latencia y costo sobre 141 casos (84 publicados + 57 propios) | `python scripts/evaluar.py --juez --alternativas ...` (README §5) |
| `comparacion/<alternativa>.json` | Resultado por caso de cada alternativa (cada criterio, latencia, tokens, costo) | ídem |
| `api_punta_a_punta.json` | 47 casos enviados por HTTP a la API en Docker (4 concurrentes): contrato, exactitud y latencia reales | `python scripts/probar_api.py --limite 47` |
| `resiliencia.json` | MLflow detenido con la API en marcha: `/health` = `degradado` de inmediato, los pedidos siguen respondiendo, 422/404, recuperación y traza guardada después | `python scripts/prueba_resiliencia.py` |
| `revision_externa/` | Revisión independiente con Antigravity (Gemini 4 Neon High) en tres rondas (código, regresiones y checklist final de entregables) y la respuesta punto por punto | DECISIONES.md §11 |
| `capturas/` | MLflow: experimentos, trazas de la API, detalle de una traza (spans, tokens, costo), evaluaciones, calificaciones por caso y métricas por run | UI de MLflow (http://localhost:5000) |

## Resultados principales

**Configuración entregada: GLM 5.3 Flash + instrucciones detalladas** (ver DECISIONES.md §4).

| | Resultado |
|---|---|
| Exactitud (pedido perfecto: estado, líneas, precios, total, fecha, motivos, sustituciones y pendientes) | **99.5%** promedio en 3 muestras independientes (140, 141 y 140 de 141) |
| Casos publicados (`mensajes_dev.jsonl`) | 84/84 en las 3 muestras |
| Mensaje al cliente (juez LLM: coherente, cordial, menciona la revisión) | 100% |
| API de punta a punta (HTTP, Docker, 4 concurrentes) | 47/47 perfectos y con contrato válido; p50 1.1 s, p95 2.0 s |
| Costo | ≈ US$ 0.0002 por pedido |
| MLflow detenido | La API responde 200 (1.3–1.4 s, llamadas reales al modelo); `/health` → `degradado` en la primera consulta (1.7 s); vuelve a `ok` y la traza posterior queda guardada |
| Pruebas automatizadas (sin LLM ni MLflow) | 115 pruebas en ~3 s |

| Alternativa | Perfectos | Latencia p50 / p95 | Costo por pedido |
|---|---|---|---|
| **GLM 5.3 Flash · detallada** | **99.5%** (3 muestras) | 3.0–3.6 s / 4.9–6.6 s¹ | **US$ 0.0002** |
| Claude Haiku 5.5 · detallada | 98.6% | 3.2 s / 5.3 s¹ | US$ 0.0008 |
| Tencent Hy4 Flash · detallada | 99.3% (2 timeouts en la 1.ª corrida) | 10.8 s / 50.2 s¹ | US$ 0.0005 |
| Gemini Hydrogen · detallada (v2 de instrucciones, 129 casos) | 99.2% | 4.4 s / 6.1 s¹ | US$ 0.0051 |
| GLM 5.3 Flash · básica | 65.2% | 3.2 s / 5.7 s¹ | US$ 0.0002 |

¹ Con 8 solicitudes concurrentes durante la evaluación.

## Capturas
1. `01_mlflow_experimentos.png` — experimentos `novadistribuidora-pedidos` (trazas de la API) y
   `novadistribuidora-evaluacion` (runs de evaluación).
2. `02_mlflow_trazas_api.png` — trazas de solicitudes reales a la API con estado, duración y tokens.
3. `03_mlflow_traza_detalle.png` — una traza: `interpretar_pedido → extraer_menciones → ChatOpenAI →
   aplicar_politicas → redactar_mensaje`, con entrada, salida, tokens y costo.
4. `04_mlflow_evaluaciones.png` — runs de evaluación de cada alternativa con sus calificadores.
5. `05_mlflow_evaluacion_glm_detalle.png` — la evaluación de la configuración entregada: 141 trazas (una por
   caso) y sus 12 calificadores, incluido el juez del mensaje al cliente.
6. `06_mlflow_runs_metricas.png` — métricas por run (exactitud por criterio, latencia y costo).
