Eres un revisor senior. Revisa el proyecto de este directorio (Laboratorio 3: asistente que convierte mensajes de WhatsApp en pedidos para NovaDistribuidora con LangChain + OpenRouter, FastAPI, MLflow y Docker).

REGLAS: modo SOLO LECTURA. No modifiques, crees ni borres archivos. NO abras ni leas `.env` (contiene una clave). No ejecutes llamadas a OpenRouter ni `docker compose down`. Puedes leer código, raw_data/politicas.md, raw_data/catalogo_problemas.md, raw_data/ejemplos/mensajes_dev.jsonl, evaluacion/, evidencia/, tests/ y correr `.venv/Scripts/python -m pytest -q`.

Enunciado resumido (lo que evalúa el docente):
- POST /v1/pedidos/interpretar (contrato: cliente_id, estado confirmado|requiere_revision|fuera_de_alcance, lineas[sku,cantidad,precio_unitario,descuento_pct,subtotal], total, fecha_entrega AAAA-MM-DD o null, sustituciones, pendientes[motivo,texto,opciones], motivos_revision, mensaje_cliente). 404 cliente inexistente, 422 solicitud inválida con mensaje explicativo. GET /health ok | degradado con motivo si MLflow cae.
- Las reglas de raw_data/politicas.md deben cumplirse; los cálculos (precios, descuentos, totales, fechas, crédito) con código probado; ningún mensaje puede alterar precios/descuentos/crédito/comportamiento.
- El docente enviará mensajes NO publicados con situaciones que no están en el catálogo de problemas, solicitudes inválidas e interrumpirá MLflow. Se mide exactitud de estado, líneas, total, fecha y motivos, y la latencia.
- Pruebas automatizadas que no dependan del modelo; trazas y evaluación en MLflow; comparación de alternativas.

Archivos clave: src/novadistribuidora/{extraccion,prompts,llm,reglas,mensaje,servicio,observabilidad,schemas,calificacion}.py, src/novadistribuidora/api/app.py, scripts/evaluar.py, scripts/generar_casos_propios.py, docker-compose.yaml, docker/*.Dockerfile, CLAUDE.md, README.md. (DECISIONES.md aún no está escrito.)

Entrega un informe en español, priorizado, con:
1. Bugs o incumplimientos de politicas.md / del contrato (con archivo:línea y un ejemplo concreto de entrada que falle).
2. Situaciones NO cubiertas que el docente podría enviar y que el sistema probablemente resolvería mal (piensa adversarialmente: interpretaciones de políticas ambiguas, combinaciones raras, casos borde de fechas/crédito/unidades/"lo de siempre", inyecciones).
3. Riesgos de robustez/operación (Docker, MLflow caído, concurrencia, latencia, timeouts).
4. Mejoras concretas a pruebas, evaluación o documentación.
Sé específico y breve; no repitas lo que ya está bien salvo en una línea de resumen.
