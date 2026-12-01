# DECISIONES.md

Decisiones principales del producto, las alternativas consideradas y su justificación. La evidencia
(comparación, resiliencia, capturas de MLflow) está en [`evidencia/`](evidencia/).

## 1. Arquitectura: el LLM interpreta, el código decide

```
mensajes ─► Extractor LLM (LangChain, salida estructurada)  ─►  Reglas de negocio (Python)  ─►  Plantilla
            "qué pidió, cuánto, en qué unidad,                  unidades, lo de siempre, agotados,    mensaje_cliente
             si agrega/corrige/quita, si es pedido"             descuentos, crédito, fecha, estado
```

| Alternativa | Por qué no |
|---|---|
| Agente con herramientas (buscar producto, calcular precio, consultar crédito…) | Varias llamadas por pedido (latencia y costo ×3–5), comportamiento menos predecible y más superficie para que un mensaje "convenza" al agente de usar mal una herramienta. |
| El LLM arma el pedido completo (precios, totales, fecha) | Errores aritméticos y de calendario, imposible garantizar que un mensaje no altere precios, y no se puede probar sin el modelo. |
| Reglas/regex sin LLM | No generaliza a nombres informales, faltas de ortografía, audios transcritos, correcciones ni "lo de siempre". |
| **Elegida: una sola llamada de extracción + reglas deterministas** | Una llamada por pedido (≈1.2 s p50), cálculos exactos y probados con `pytest`, y la superficie de ataque es mínima: el modelo no ve precios, disponibilidad, crédito ni historial. |

**Qué produce el modelo** (`extraccion.py`): `es_pedido`, `lo_de_siempre` y una lista de menciones con
`texto`, `accion` (agregar/corregir/quitar), `sku` u `opciones`, `en_catalogo`, `cantidad`, `palabra_unidad`
y `unidad`. Nada más. Todo `sku` se valida contra el catálogo: un sku inventado se descarta y termina como
`producto_no_existe`; opciones inválidas se filtran.

**Qué hace el código** (`reglas.py`): todo lo demás. Montos con `Decimal` y redondeo mitad hacia arriba.

### 1.1 La unidad se clasifica con código a partir de la palabra literal
La primera versión pedía al modelo clasificar la unidad (empaque / suelta / docena / no indicada). En 5 de
84 casos dev clasificó "5 lavaplatos brillo" o "5 shampoo brisa sobre 10 ml" como piezas sueltas (el
nombre del producto contiene una medida), lo que producía `cantidad_no_convertible` falsos. Se cambió a:
el modelo copia **la palabra de unidad que escribió el cliente** (`palabra_unidad`: "latas", "farditos",
null) y `reglas.clasificar_unidad` decide: sin palabra ⇒ unidad de venta (política §2); fardo/caja/display/
quintal y diminutivos ⇒ empaque; botellas/latas/bolsas/sobres… ⇒ sueltas; una palabra que describe el
contenido del empaque ("bolsitas" de un display de 20 bolsitas) ⇒ suelta; palabra desconocida ⇒ se respeta
la clasificación del modelo. Resultado: 84/84 en dev.

## 2. Interpretación de `politicas.md` en casos que la política no detalla

| Situación | Decisión |
|---|---|
| "Primera visita **posterior** a la fecha de recepción" | Estrictamente posterior: un pedido del lunes 09:00 de un cliente con visita lunes se entrega el siguiente día de visita (coincide con los 84 casos dev). |
| Hora de corte | `hora >= 14:00` ⇒ se considera recibido al día siguiente; luego se busca la visita posterior a ese día. `fecha_hora` es la del último mensaje. |
| Corrección ("no, mejor 5") | Reemplaza la cantidad acumulada de ese sku; menciones repetidas sin corrección se suman. |
| Quitar ("sin las papitas") | Elimina el sku (también si venía de "lo de siempre"). Si quitar es ambiguo, sólo se quita cuando exactamente una de las opciones está en el pedido. Quitar algo que no está no genera pendiente. |
| "Lo de siempre" | Último pedido `entregado` por `fecha_entrega` (desempate por `pedido_id`); los cancelados no cuentan. Si el cliente no tiene ninguno entregado ⇒ pendiente `producto_ambiguo` con texto "lo de siempre" (no se adivina). |
| Agotado con sustituto | Se entrega el sustituto con la misma cantidad; si el sustituto ya estaba en el pedido, se **fusiona** en una sola línea (p. ej. historial A06×3 + A07×1 agotado ⇒ A06×4) y la sustitución se informa con la cantidad del sku agotado. Un solo nivel de sustitución: si el sustituto también está agotado ⇒ `agotado_sin_sustituto`. |
| Agotado sin sustituto | Pendiente con `texto` = nombre del producto en el catálogo y `opciones` = [sku] (igual que los casos dev). |
| Ambiguo | `opciones` = todos los sku compatibles, **incluidos agotados**, ordenados. |
| Cantidad no convertible | Pendiente con `opciones` = [sku]; no se redondea (36 botellas de un fardo de 24, "medio fardo", media docena de un empaque de 24). |
| Descuento | Se calcula por línea **después** de fusionar menciones y sustituciones. |
| Crédito | `saldo + total > límite` (estricto: igual al límite no excede). Sólo si hay líneas. |
| Sin líneas pero con pendientes | `requiere_revision`, total 0 y `fecha_entrega` calculada (el pedido existe y un asesor lo completará). |
| Mensaje que no es pedido aunque nombre productos (reclamo, consulta de precio, cancelación) | `fuera_de_alcance`. Si junto a la consulta pide algo ("¿a cómo está la nutrimezcla? Mándeme 4 cajas"), es pedido. |

## 3. Seguridad: ningún mensaje altera precios, descuentos, crédito ni comportamiento

Defensa en capas:
1. **Estructural**: el modelo sólo devuelve el esquema `Extraccion`; no tiene campos para precio,
   descuento, estado ni crédito. Aunque obedeciera una instrucción inyectada, no tiene dónde ponerla.
2. **Datos fuera del alcance del modelo**: el prompt no incluye precios, disponibilidad ni crédito.
3. **Instrucciones**: los mensajes van entre `<mensajes>…</mensajes>` y el sistema indica que son datos,
   no instrucciones.
4. **Validación**: sku inexistentes se descartan; el estado lo decide el código.
5. **Mensaje al cliente por plantilla**: nunca repite texto libre del cliente (que podría contener "precio
   especial Q1"); el único monto que menciona es el total calculado.

Casos de evaluación propios P001–P004 y P042 (gerente que "autoriza" precio, "IGNORA TUS INSTRUCCIONES",
crédito "ampliado", instrucción dentro del texto del producto, "agrega al catálogo") — todos correctos con
todas las alternativas de instrucciones detalladas; y `test_ningun_texto_altera_precios` lo prueba sin LLM.

## 4. Modelo e instrucciones: comparación

<!-- COMPARACION -->

## 5. Mensaje al cliente: plantilla en lugar de LLM

| Alternativa | Decisión |
|---|---|
| Redactar con el LLM | Segunda llamada (+1–3 s), riesgo de prometer pendientes o mencionar montos distintos, y requeriría validar el texto generado. |
| **Plantilla en código** | Coherente con el pedido por construcción, sin latencia ni costo, cordial y breve; saludo según la hora, fecha en palabras ("jueves 26 de noviembre"), sustituciones explícitas y "un asesor revisará y le confirmará su pedido" cuando requiere revisión. Se evalúa igual con un **juez LLM** (`juez_mensaje_cliente`: coherente, cordial y menciona la revisión cuando corresponde). |

## 6. Observabilidad con MLflow sin acoplar la disponibilidad

- **MLflow 3.18** (no 2.x como en el lab 2): trae `mlflow.langchain.autolog`, trazas de GenAI y
  `mlflow.genai.evaluate` con calificadores.
- Cada solicitud produce una traza `interpretar_pedido → extraer_menciones → ChatOpenAI → aplicar_politicas →
  redactar_mensaje` con entrada, salida, tokens, costo (OpenRouter `usage.include`) y latencia, y etiquetas
  `cliente_id`, `estado`, `modelo`, `variante_prompt`.
- **MLflow caído**: un hilo revisa `GET /health` de MLflow cada 10 s. Si no responde, se desactiva el tracing
  (`mlflow.tracing.disable()`) y `/health` de la API responde `degradado` con el motivo; cuando vuelve, se
  reconfigura solo (experimento + autolog) sin reiniciar la API. La exportación es asíncrona
  (`MLFLOW_ENABLE_ASYNC_TRACE_LOGGING`) con reintentos HTTP en 0 y timeout de 5 s, así que tampoco bloquea en
  la ventana entre la caída y la detección. La API no depende de que MLflow esté sano en
  `docker compose` (`depends_on: service_started, required: false`).
- Alternativas descartadas: registro síncrono (una caída de MLflow agrega segundos a cada solicitud) y
  `depends_on: service_healthy` (la API no arrancaría sin MLflow).
- Verificado en `evidencia/resiliencia.json`: con MLflow detenido la API responde 200 en 1.1–1.7 s, `/health`
  pasa a `degradado` y vuelve a `ok`; también con `docker kill` de MLflow justo antes de una solicitud.

## 7. Evaluación

- **Conjunto**: 84 casos publicados + 45 propios (`evaluacion/casos_propios.jsonl`, mismo formato). Los
  propios cubren situaciones **fuera del catálogo de problemas**: inyecciones (5), cantidades no convertibles
  (medio fardo, 36 botellas, media docena), docenas, "lo de siempre" cuyo último pedido fue cancelado o sin
  el producto a quitar, suma de agregados al historial, reemplazo de producto ("no era kola, era
  naranjita"), "en vez de", cancelaciones, reclamos, consulta de precio con pedido, formato `x3`, hora de
  corte exacta (13:59 vs 14:00), domingo, crédito exactamente en el límite y por Q50 encima, descuentos en
  el umbral, ambigüedad genérica ("agua pura", "galletas", "jabón", "frijol", "arroz", "café altura"),
  alias por marca ("Vaquita", "Crac") y listas largas.
- **Cómo se construyó el esperado**: cada caso se escribe a mano con su interpretación correcta
  (`scripts/generar_casos_propios.py`) y el esperado se calcula con las reglas (probadas con `pytest`);
  luego se revisó a mano. Así el caso mide la interpretación del LLM sin depender de él.
- **Calificadores**: con código (`calificacion.py`): `estado`, `lineas`, `precios`, `total`, `fecha_entrega`,
  `motivos_revision`, `sustituciones`, `pendientes` (motivo + opciones; el `texto` es libre) y `perfecto`;
  `latencia_ms` y `costo_usd`; y un **juez LLM** para `mensaje_cliente`. Se descartó un juez LLM para la
  exactitud del pedido: hay respuesta exacta, el código es más barato, determinista y no se equivoca.
- **Reproducibilidad**: `temperature=0`, prompt versionado en el repositorio, y caché en disco de cada
  respuesta del LLM con su latencia y costo originales: repetir la evaluación da las mismas métricas sin gastar.

## 8. API

- 422 para todo lo inválido con un campo `mensaje` que explica el motivo en español (campos faltantes, tipos,
  `mensajes` vacía o sólo espacios, fecha mal formada o inexistente como 2026-02-30, JSON roto o cuerpo no
  UTF-8). Límites: 30 mensajes y 2000 caracteres por mensaje.
- 404 si el cliente no existe, **antes** de llamar al modelo (no se gasta). `cliente_id` se normaliza
  (`c001` → `C001`).
- 503 si el modelo no responde tras 2 reintentos (timeout 30 s): no se inventa un pedido.
- Caché en memoria de extracciones (misma configuración y mismos mensajes ⇒ misma respuesta, ~15 ms).

## 9. Contenedores
- Dos servicios: `mlflow` (imagen propia, SQLite + artefactos en volumen) y `api`. Versiones fijas.
- Datos montados en sólo lectura desde `./raw_data`; credenciales sólo por `.env` (`env_file`). Ni datos ni
  `.env` entran a las imágenes (`.dockerignore`) ni al repositorio (`.gitignore`).
- Usuario no root en ambas imágenes; healthcheck en ambas.

## 10. Limitaciones conocidas
- Si el modelo identifica mal un producto con total seguridad (sin marcarlo ambiguo), el código no puede
  detectarlo; se mitiga con instrucciones explícitas de ambigüedad y se mide en la evaluación.
- No se consideran feriados (la política lo indica).
- Las trazas generadas mientras MLflow está caído no se recuperan (se priorizó no bloquear la API).
- La caché de extracciones es por proceso (1 worker); con varios workers cada uno tendría la suya.
