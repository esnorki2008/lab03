# Evidencia de funcionamiento

| Archivo | Qué muestra | Cómo se reproduce |
|---|---|---|
| `comparacion/resumen.md` / `resumen.json` | Comparación de alternativas (modelos e instrucciones) en calidad, latencia y costo sobre 129 casos (84 publicados + 45 propios) | `python scripts/evaluar.py --juez --alternativas ...` (README §5) |
| `comparacion/<alternativa>.json` | Resultado por caso de cada alternativa (cada criterio, latencia, tokens, costo) | ídem |
| `api_punta_a_punta.json` | 40 casos enviados por HTTP a la API en Docker (4 concurrentes): contrato, exactitud y latencia reales | `python scripts/probar_api.py` |
| `resiliencia.json` | MLflow detenido con la API en marcha: la API sigue respondiendo, `/health` = `degradado` y se recupera; 422 y 404 | `python scripts/prueba_resiliencia.py` |
| `capturas/` | MLflow: trazas de la API, detalle de una traza (spans, tokens, costo), evaluaciones y comparación de runs | UI de MLflow (http://localhost:5000) |

<!-- RESULTADOS -->
