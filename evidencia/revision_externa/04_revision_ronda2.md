### (a) Verificación de correcciones y regresiones

**Pruebas:** `pytest -q` pasa **100/100** (sin tocar MLflow gracias al nuevo `ObsFalsa`).

Todas las correcciones del bloque "Aceptado" quedaron implementadas y resuelven los hallazgos originales **con las dos regresiones de código y el desfase documental detallados en (c)**:
- **Bien resueltos:** `armar_pedido` en piezas sueltas `Decimal` (sumas `12+12`, correcciones en ambos sentidos, `cantidad=0`, `quitar` ambiguo con `>1` presente, `en_catalogo=false`, `cantidad_incierta`), `clasificar_unidad` por tokens/`_MEDIDAS`/`presentacion` vs `unidades_por_empaque`, `fecha_hora` con regex estricta, `"le enviaríamos"`, neutralización de `<mensajes>`, MLflow `--workers 1`, reset de `_configurado`, timeout `20s`/1 reintento, eliminación de `ultimo_uso`, caché atómica con esquema, `evaluar.py` en una sola llamada dentro de la traza + `_fmt` para `None` + presupuesto del juez, y `prueba_resiliencia.py` con verificación de traza post-recuperación.
- **Detalle menor pendiente de tu punto 1.1:** `quitar` ahora limpia `ambiguos`, pero si el cliente pide un producto inexistente y luego lo quita (`"2 cajas de cerveza y 1 de kola 600, mejor quíteme la cerveza"`), `cerveza` sigue quedando en `otros` (`producto_no_existe`).

---

### (b) Evaluación de los puntos "No aceptado"

**Ninguno me parece un error grave.** Son decisiones razonables y defendibles:
- **Multiplicadores/penúltimo pedido/condicionales fuera de esquema:** correcto no inflar `Extraccion` por casos fuera de `politicas.md`; **solo falta escribirlos en `DECISIONES.md` §10**, donde todavía no aparecen.
- **`fecha_hora` estricta (`422` con segundos/offset):** coherente con el contrato `AAAA-MM-DDTHH:MM` y ahora consistente al rechazar también `"2026-1-5T9:5"`. Conviene dejarlo explícito en `DECISIONES.md` §8.
- **`env_file required: true`, generación de `casos_propios` con `armar_pedido` (respaldado por 100 unit tests) y `/health` síncrono (con timeout 1 s):** todos sensatos para el alcance del laboratorio.

---

### (c) Hallazgos nuevos (máximo 5, priorizados)

1. **[Alta · Regresión] `_palabra_de_unidad` descarta unidades válidas seguidas de un dígito** — [reglas.py:197-207](src/novadistribuidora/reglas.py#L197-L207)
   - `all(re.match(r"\s*\d", texto[i:]))` anula `palabra_unidad` siempre que vaya antes de cualquier número en `m.texto`, sin comprobar si esa palabra realmente pertenece a `producto.nombre`/`presentacion`.
   - **Entradas que fallan:** `"48 botellas 600 ml de agua pura"`, `"36 botellas 1.5 l de kola"`, o `"latas 48 de energía max"` → `_palabra_de_unidad` devuelve `None` → `clasificar_unidad` retorna `"no_indicada"` → **ordena 48 / 36 / 48 fardos** (Q2,880 / Q5,184 / Q7,200) en lugar de 2 fardos / `cantidad_no_convertible` / 4 fardos.
   - **Corrección:** descartar solo si `p` aparece en `sin_acentos(producto.nombre + " " + producto.presentacion)` **y** no aparece precedida de un número (`\d\s+p`).

2. **[Alta · Regresión] `quitar` por SKU específico borra pendientes ambiguos distintos si comparten ese SKU** — [reglas.py:245-246](src/novadistribuidora/reglas.py#L245-L246)
   - `if set(k) & set(candidatos)` elimina cualquier pendiente en `ambiguos` que intersecte con el SKU quitado.
   - **Entrada que falla:** `"2 de pasta, 3 cajas de pasta dental sonrisa y 1 de sal pacífico. Mejor quíteme la pasta dental sonrisa"` → `quitar("P03", [], ...)` intersecta `("A09", "A10", "P03")` y **elimina el pendiente de `"pasta"`** → devuelve **`estado="confirmado"`** solo con `A11`, perdiendo `"pasta"` silenciosamente.
   - **Corrección:** eliminar `clave` solo cuando `not sku` y `set(clave) <= set(candidatos)` (es decir, cuando lo que se quita es precisamente la referencia ambigua).

3. **[Media] `quitar` elimina el producto agotado aunque no venga de `"lo de siempre"`, e ignora cantidades parciales (`"1 menos"`)** — [reglas.py:249-255](src/novadistribuidora/reglas.py#L249-L255), [reglas.py:261-263](src/novadistribuidora/reglas.py#L261-L263)
   - **Entrada 1:** `"2 cajas de aceite dorado y 1 caja de aceite palma real. Mejor quíteme el aceite dorado"` → el cliente no sabe que `A07` está agotado y solo pidió quitar `A06`, pero `quitar("A06")` borra ambos y devuelve `fuera_de_alcance` en vez de entregar `A06 x 1` (sustitución de `A07`).
   - **Entrada 2:** `"Lo de siempre pero 1 fardo menos de azúcar dulzura"` (`C001` tiene `A05 x 3` en historial): el LLM no conoce la cantidad previa del historial para emitir `corregir 2`; si emite `quitar A05 cantidad=1`, se eliminan los 3 fardos completos.

4. **[Media] Ventana ciega residual de 2 s en `GET /health` tras una consulta previa** — [observabilidad.py:75-81](src/novadistribuidora/observabilidad.py#L75-L81)
   - **Escenario que falla:** si el script del docente ejecuta `GET /health` (`ok`), inmediatamente `docker kill mlflow` (~0.3 s) y enseguida `GET /health` (<2 s después), `revisar_si_vieja(max_edad_s=2.0)` devuelve `ok` en caché. Como el sondeo en red Docker cuesta ~2 ms (y `ConnectionRefused` <5 ms), en `/health` conviene sondear siempre (`max_edad_s=0` o `0.2`).

5. **[Media · Entregables] Placeholders sin llenar y cifras/reglas desactualizadas en documentación y evidencia** — [DECISIONES.md:45,74,90,103,128](DECISIONES.md#L74), [evidencia/README.md:5,11](evidencia/README.md#L11), [README.md:85](README.md#L85), [evidencia/comparacion/resumen.md](evidencia/comparacion/resumen.md)
   - Quedan marcadores literales `<!-- COMPARACION -->` ([DECISIONES.md:74](DECISIONES.md#L74)) y `<!-- RESULTADOS -->` ([evidencia/README.md:11](evidencia/README.md#L11)).
   - `DECISIONES.md`, `README.md:85`, `evidencia/README.md` y `evidencia/comparacion/resumen.md` siguen reportando **45 propios / 129 casos** (sin columnas `Prompt` / `Juez mensaje`), cuando `casos_propios.jsonl` ya tiene **57** (141 total); además `DECISIONES.md` aún documenta `2 reintentos / 30 s` (línea 128), el `quitar` ambiguo viejo (línea 45), `/health` cada 10 s sin re-sondeo (línea 90) y le faltan en §10 las limitaciones de tu lista "No aceptado".
