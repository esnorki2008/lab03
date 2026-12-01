REVISIÓN FINAL (tercera ronda). Mismas reglas: SOLO LECTURA, no leas .env, no modifiques archivos, no llames a OpenRouter ni a docker.

Desde tu segunda ronda corregí tus 5 hallazgos y además: (1) red de seguridad para medidas que el modelo no copió ("50 libras de azúcar" buscando "<cantidad> <medida>" + palabra del producto en los mensajes), (2) una palabra que sólo es parte del nombre del producto ("2 lavaplatos") no es unidad, (3) mensaje al cliente nombra productos del catálogo en pendientes, (4) juez LLM = Claude Haiku 5.5 con nombres de producto y día de la semana precalculado, (5) benchmark final de 141 casos con GLM (3 muestras), Haiku, Hy4 Flash, GLM básica (+ Hydrogen previo), (6) DECISIONES.md completo, evidencia/README.md, capturas.

Revisa el repositorio como lo haría el docente con este enunciado y responde:

A) CHECKLIST DE ENTREGABLES — para cada punto di OK / FALTA / PARCIAL con archivo de respaldo:
 1. App LangChain + OpenRouter configurada en .env; salida estructurada; cálculos de negocio en código probado; ningún mensaje altera precios/descuentos/crédito/comportamiento.
 2. FastAPI con el contrato del Anexo (200 con todos los campos, 404, 422 con mensaje explicativo, GET /health ok|degradado con motivo), validación y pruebas automatizadas que no dependen del modelo.
 3. Trazas MLflow por solicitud; conjunto de evaluación con casos propios en el MISMO formato que mensajes_dev.jsonl; calificaciones de calidad; comparación de ≥2 alternativas en calidad, latencia y costo que respalde la configuración.
 4. `docker compose up` siguiendo el README levanta API (puerto 8000) y MLflow; datos y credenciales fuera de imágenes y repo; .env.example con el modelo; si MLflow cae la API sigue y /health lo refleja.
 5. Repo con estructura clara; CLAUDE.md; README con instrucciones para levantar Y para reproducir la evaluación; DECISIONES.md con decisiones, alternativas y justificación incluida la elección del modelo.
 6. Carpeta evidencia/ con resultados de la comparación y capturas de trazas y evaluaciones en MLflow.
 7. Instrucciones para que el docente coloque los archivos publicados en la carpeta indicada.

B) DOCUMENTACIÓN vs CÓDIGO/EVIDENCIA: inconsistencias concretas (cifras, nombres de archivos, comandos que no funcionarían, secciones que contradicen el código, referencias a archivos inexistentes, conteo de pruebas/casos, puertos, nombres de modelos/variables de entorno). Verifica que cada comando del README exista y tenga los flags correctos (`scripts/*.py --help` mentalmente leyendo argparse).

C) Riesgos de último minuto para la evaluación automática del docente (máximo 5, con entrada concreta).

Responde breve y priorizado; si todo está bien en un punto, una línea.
