### A) Checklist de entregables

1. **LangChain + OpenRouter, salida estructurada, reglas en código y defensa contra inyecciones:** **OK** — [llm.py](src/novadistribuidora/llm.py), [extraccion.py](src/novadistribuidora/extraccion.py), [reglas.py](src/novadistribuidora/reglas.py), [prompts.py](src/novadistribuidora/prompts.py), [mensaje.py](src/novadistribuidora/mensaje.py).
2. **FastAPI contrato del Anexo (200/404/422/`/health`) y pruebas sin modelo:** **OK** — [api/app.py](src/novadistribuidora/api/app.py), [schemas.py](src/novadistribuidora/schemas.py), [tests/](tests) (**109/109** pruebas pasan y `ruff check` sin advertencias).
3. **Trazas MLflow, casos propios con mismo esquema que `mensajes_dev.jsonl`, calificadores y comparación ≥2 alternativas:** **OK** — [observabilidad.py](src/novadistribuidora/observabilidad.py), [servicio.py](src/novadistribuidora/servicio.py), [evaluacion/casos_propios.jsonl](evaluacion/casos_propios.jsonl) (57 casos, claves 100% idénticas a `mensajes_dev.jsonl`), [scripts/evaluar.py](scripts/evaluar.py), [evidencia/comparacion/resumen.md](evidencia/comparacion/resumen.md) (5 alternativas).
4. **`docker compose up` (API :8000 + MLflow :5000), datos/credenciales fuera de repo e imágenes, `.env.example` y degradación sin MLflow:** **OK** — [docker-compose.yaml](docker-compose.yaml), [docker/api.Dockerfile](docker/api.Dockerfile), [docker/mlflow.Dockerfile](docker/mlflow.Dockerfile), [.gitignore](.gitignore), [.dockerignore](.dockerignore), [.env.example](.env.example), [evidencia/resiliencia.json](evidencia/resiliencia.json).
5. **Estructura clara, `CLAUDE.md`, `README.md` (levantar + evaluar) y `DECISIONES.md`:** **OK** — [README.md](README.md), [CLAUDE.md](CLAUDE.md), [DECISIONES.md](DECISIONES.md) (hashes `88e3cc06` y `e156fb3d` coinciden exactamente con el código actual).
6. **Carpeta `evidencia/` con comparación y capturas de MLflow:** **OK** — [evidencia/README.md](evidencia/README.md), `evidencia/comparacion/*.json` y 6 capturas en `evidencia/capturas/`.
7. **Instrucciones para colocar archivos publicados:** **OK** — [README.md:20-38](README.md#L20-L38) (árbol exacto de `raw_data/`).

---

### B) Documentación vs código y evidencia (inconsistencias menores)

Todos los comandos y flags de `README.md` y `evidencia/README.md` existen y coinciden con `argparse` en `scripts/*.py`, y todos los archivos referenciados existen. Discrepancias puntuales encontradas:

1. **Default de `LLM_MODEL_JUEZ` desalineado:** [.env.example:8](.env.example#L8) y [DECISIONES.md:131](DECISIONES.md#L131) usan `anthropic/claude-haiku-5.5`, pero el valor por defecto en [config.py:68](src/novadistribuidora/config.py#L68) sigue siendo `"z-ai/glm-5.3-flash"`. Si alguien ejecuta `evaluar.py --juez` sin esa variable en `.env`, usará GLM en vez de Haiku.
2. **Conteo de pruebas:** [DECISIONES.md:240](DECISIONES.md#L240) dice **`105 en total`**, mientras `pytest -q` y [evidencia/README.md:24](evidencia/README.md#L24) reportan **109**.
3. **Conteo de inyecciones y latencia de resiliencia:** [DECISIONES.md:172](DECISIONES.md#L172) dice `inyecciones (5)` pero son **6** (`P001–P004`, `P042`, `P050`, como lista la línea 86); [DECISIONES.md:166](DECISIONES.md#L166) dice `1.1–1.7 s` pero en [evidencia/resiliencia.json:83](evidencia/resiliencia.json#L83) y [evidencia/README.md:23](evidencia/README.md#L23) es `1.0–1.7 s`.
4. **Ejemplo de comparación en [README.md:89-90](README.md#L89-L90):** funciona, pero todavía usa `~google/gemini-hydrogen-latest:detallada` (que [DECISIONES.md:112](DECISIONES.md#L112) advierte que es un alias móvil caro) en lugar de `anthropic/claude-haiku-5.5:detallada` / `tencent/hy4-flash:detallada`. (Detalle cosmético adicional: las capturas saltan de `05_` a `07_`, aunque `evidencia/README.md` enlaza bien `07_`.)

---

### C) Riesgos de último minuto para la evaluación automática del docente (verificados con código)

1. **[Alta · Regresión nueva] `_palabra_de_unidad` descarta unidades reales cuando la cantidad viene escrita en palabras (español)** — [reglas.py:235-237](src/novadistribuidora/reglas.py#L235-L237)
   - Cuando `palabra_unidad` coincide con una palabra de `producto.nombre` o `producto.presentacion` (`sobres` en `P02`, `bolsitas` en `S04/S05/S06`, `paquetes` en `S01/S02/S03`, `rollos` en `L04/L05`, `barras` en `L02`), la línea 235 solo la acepta si va precedida de un **dígito `\d`**, ignorando números en letras (muy frecuentes en audios y `mensajes_dev.jsonl`).
   - **Entradas verificadas que fallan hoy:**
     - `"doce sobres de shampoo brisa"` → devuelve **`confirmado`, 12 displays (288 sobres, Q432)** en vez de `cantidad_no_convertible`.
     - `"diez bolsitas de papitas doradas"` → **`confirmado`, 10 displays (Q480)** en vez de `cantidad_no_convertible`.
     - `"doce rollos de papel suave 4"` → **`confirmado`, 12 fardos (576 rollos, Q2,462.40)** en vez de `cantidad_no_convertible`.
     - `"dos barras de jabón lavandero"` → **`confirmado`, 2 cajas (50 barras, Q400)** en vez de `cantidad_no_convertible`.

2. **[Alta · Regresión nueva] `_medida_en_texto` produce falsos `cantidad_no_convertible` por coincidencia con la presentación escrita completa o con otro producto cercano** — [reglas.py:201-216](src/novadistribuidora/reglas.py#L201-L216)
   - **Fallo 1 (presentación con palabra completa):** `presentacion` es `"3l"`, `"1lb"`, `"5lb"`, `"1l"`, así que `"3litros" in "3l"` es `False`.
     - **Entrada verificada:** `"3 de kola de 3 litros"` (o `"5 de azúcar dulzura 5 libras"`, `"1 de cloro blancura 1 litro"`, `"1 de arroz la ceiba 1 libra"`) → marca **`cantidad_no_convertible`** en vez de `confirmado`.
   - **Fallo 2 (contaminación entre productos en la ventana de 40 caracteres):**
     - **Entrada verificada:** `"5 libras de frijol negro y 5 de azúcar dulzura"` → al evaluar `A05` (`cantidad=5`, `palabra_unidad=None`), encuentra `"5 libras"` (del frijol) y halla `"azucar"` dentro de los 40 caracteres siguientes → contamina `A05` como **`cantidad_no_convertible`** y lo borra de `lineas`.

3. **[Media] `GET /health` tarda ~6.7 s justo después de `docker compose stop mlflow` por resolución DNS** — [observabilidad.py:70](src/novadistribuidora/observabilidad.py#L70), [evidencia/resiliencia.json:67](evidencia/resiliencia.json#L67)
   - En Docker, al detener el contenedor `mlflow`, `getaddrinfo("mlflow")` ignora el `timeout=1.0` del socket y bloquea **6.73 s** hasta devolver `URLError` (como quedó registrado en `evidencia/resiliencia.json:67`). Si el script del docente consulta `GET /health` con `timeout=3` o `5 s`, podría expirar en ese primer llamado.

4. **[Baja] `quitar` sobre producto inexistente puede eliminar otro producto inexistente si comparten palabra de unidad** — [reglas.py:278-280](src/novadistribuidora/reglas.py#L278-L280)
   - `palabras = {t for t in _tokens(texto) if len(t) > 3}` incluye `"caja"`, `"fardo"`, `"bolsa"`, etc.
   - **Entrada que falla:** `"2 cajas de cerveza y 2 cajas de vino. Mejor quíteme las cajas de cerveza"` → si ambos pendientes guardaron `"cajas"` en `texto`, la intersección por `"caja"` elimina también el pendiente de `"vino"`. Basta filtrar `t not in _VOCABULARIO_UNIDADES`.

5. **[Baja] No determinismo residual de `z-ai/glm-5.3-flash` con razonamiento activo** — [DECISIONES.md:125-129](DECISIONES.md#L125-L129)
   - Ya medido y documentado honestamente (99.5% promedio en 3 muestras, 1 error ocasional de interpretación en `P036` o `P044`); no hay bug de código, solo tenerlo presente para la corrida del docente.
