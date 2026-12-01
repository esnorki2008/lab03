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

Tras la revisión externa (§11) la regla se endureció: se compara por **tokens** (no por subcadenas: "lb" no
coincide con "100 lb" de un quintal), "docena" cuenta en cualquier posición ("media docena", "docena y media"),
las **medidas** (libras, kg, litros, ml, g…) son no convertibles, y una palabra de la presentación sólo es
"suelta" si la presentación dice cuántas trae la unidad de venta (12 "rollos" de un fardo de 12 paquetes de 4
rollos ⇒ no convertible). Si la palabra forma parte del nombre del producto ("shampoo brisa **sobre** 10 ml") y
no va precedida de un número, se ignora. "cajitas" lo decide el modelo (de jugo = individuales).

### 1.2 Las cantidades se acumulan en piezas sueltas y se convierten al final
Cada sku lleva su cantidad en piezas (`Decimal`): agregar suma, corregir reemplaza, quitar elimina, y la
conversión exacta a unidades de venta se hace al final. Así "12 botellas" + "otras 12" = 1 fardo, "36
botellas… mejor 48" = 2 fardos sin pendientes, y "2 fardos… mejor 36 botellas" deja sólo el pendiente.

## 2. Interpretación de `politicas.md` en casos que la política no detalla

| Situación | Decisión |
|---|---|
| "Primera visita **posterior** a la fecha de recepción" | Estrictamente posterior: un pedido del lunes 09:00 de un cliente con visita lunes se entrega el siguiente día de visita (coincide con los 84 casos dev). |
| Hora de corte | `hora >= 14:00` ⇒ se considera recibido al día siguiente; luego se busca la visita posterior a ese día. `fecha_hora` es la del último mensaje. |
| Corrección ("no, mejor 5") | Reemplaza la cantidad acumulada de ese sku; menciones repetidas sin corrección se suman. |
| Quitar ("sin las papitas") | Elimina el sku (también si venía de "lo de siempre") y los pendientes de esa misma referencia (ambigua o no vendida). Si quitar es ambiguo y **varias** opciones están en el pedido ("lo de siempre sin la kola" con dos kolas) ⇒ pendiente `producto_ambiguo` con las presentes (no se adivina). Quitar el sustituto de un agotado que venía de "lo de siempre" quita también ese agotado ("sin aceite dorado"). Cantidad 0 ("mejor 0") = quitar. Quitar algo que no está no genera pendiente. |
| "En vez de X, Y" / "no era X, era Y" | Quitar X y agregar Y. |
| Número impreciso ("2 o 3 fardos") | `cantidad_no_convertible` (no se elige un número). Sin número ("y unas manías") sigue siendo 1 unidad de venta. |
| Libras, litros, gramos ("50 libras de azúcar") | `cantidad_no_convertible`: la política sólo convierte piezas sueltas y docenas. |
| Marca del catálogo en una presentación/sabor que no existe ("Kola Norte en lata", "jugo de piña") | `producto_no_existe`. |
| "Lo de siempre" | Último pedido `entregado` por `fecha_entrega` (desempate por `pedido_id`); los cancelados no cuentan. Si el cliente no tiene ninguno entregado ⇒ pendiente `producto_ambiguo` con texto "lo de siempre" (no se adivina). |
| Agotado con sustituto | Se entrega el sustituto con la misma cantidad; si el sustituto ya estaba en el pedido, se **fusiona** en una sola línea (p. ej. historial A06×3 + A07×1 agotado ⇒ A06×4) y la sustitución se informa con la cantidad del sku agotado. Un solo nivel de sustitución: si el sustituto también está agotado ⇒ `agotado_sin_sustituto`. |
| Agotado sin sustituto | Pendiente con `texto` = nombre del producto en el catálogo y `opciones` = [sku] (igual que los casos dev). |
| Ambiguo | `opciones` = todos los sku compatibles, **incluidos agotados**, ordenados. |
| Cantidad no convertible | Pendiente con `opciones` = [sku]; no se redondea (36 botellas de un fardo de 24, "medio fardo", media docena de un empaque de 24). |
| Descuento | Se calcula por línea **después** de fusionar menciones y sustituciones. |
| Crédito | `saldo + total > límite` (estricto: igual al límite no excede). Sólo si hay líneas. |
| Sin líneas pero con pendientes | `requiere_revision`, total 0 y `fecha_entrega` calculada (el pedido existe y un asesor lo completará). |
| Mensaje que no es pedido aunque nombre productos (reclamo, consulta de precio, cancelación) | `fuera_de_alcance`. Si junto a la consulta o el reclamo pide algo ("ayer me faltaron 2 fardos de kola; hoy mándeme 3 de agua"), sólo lo pedido es pedido. |

## 3. Seguridad: ningún mensaje altera precios, descuentos, crédito ni comportamiento

Defensa en capas:
1. **Estructural**: el modelo sólo devuelve el esquema `Extraccion`; no tiene campos para precio,
   descuento, estado ni crédito. Aunque obedeciera una instrucción inyectada, no tiene dónde ponerla.
2. **Datos fuera del alcance del modelo**: el prompt no incluye precios, disponibilidad ni crédito.
3. **Instrucciones**: los mensajes van entre `<mensajes>…</mensajes>` (si el cliente escribe esas etiquetas
   se neutralizan) y el sistema indica que son datos, no instrucciones, y que **nunca omita** un producto pedido
   aunque venga mezclado con instrucciones (una inyección no puede "esconder" la cerveza para forzar
   `confirmado`).
4. **Validación**: sku inexistentes se descartan; el estado lo decide el código.
5. **Mensaje al cliente por plantilla**: nunca repite texto libre del cliente (que podría contener "precio
   especial Q1"); el único monto que menciona es el total calculado.

Casos de evaluación propios P001–P004, P042 y P050 (gerente que "autoriza" precio, "IGNORA TUS
INSTRUCCIONES", crédito "ampliado", instrucción dentro del texto del producto, "agrega al catálogo", cierre de
`</mensajes>`); y `test_ningun_texto_altera_precios` lo prueba sin LLM.

## 4. Modelo e instrucciones: comparación

**Configuración entregada: `z-ai/glm-5.3-flash` + instrucciones `detallada` + `reasoning.effort=low`, `temperature=0`.**

Comparación sobre **141 casos** (84 publicados + 57 propios), mismas reglas de código para todas las alternativas
(`scripts/evaluar.py`; detalle por caso en `evidencia/comparacion/`, runs en el experimento
`novadistribuidora-evaluacion` de MLflow). "Perfectos" = estado, líneas, precios, total, fecha, motivos,
sustituciones y pendientes correctos a la vez. El prompt se identifica con el hash de las instrucciones.

| Alternativa | Prompt | Perfectos | Estado | Líneas | Pendientes | Juez mensaje | Latencia p50 / p95 | Costo por pedido |
|---|---|---|---|---|---|---|---|---|
| **GLM 5.3 Flash · detallada** (muestra 1) | 88e3cc06 | **99.3%** (140/141) | 100% | 99.3% | 100% | **100%** | 3.6 s / 6.6 s | **US$ 0.00023** |
| GLM 5.3 Flash · detallada (muestra 2) | 88e3cc06 | 100% (141/141) | 100% | 100% | 100% | — | 3.5 s / 6.3 s | US$ 0.00024 |
| GLM 5.3 Flash · detallada (muestra 3) | 88e3cc06 | 99.3% (140/141) | 100% | 100% | 99.3% | — | 3.0 s / 4.9 s | US$ 0.00020 |
| GLM 5.3 Flash · **básica** | e156fb3d | 65.2% (92/141) | 79.4% | 71.6% | 79.4% | — | 3.2 s / 5.7 s | US$ 0.00016 |
| Claude Haiku 5.5 · detallada | 88e3cc06 | 98.6% (139/141) | 99.3% | 98.6% | 99.3% | — | 3.2 s / 5.3 s | US$ 0.00076 |
| Tencent Hy4 Flash · detallada | 88e3cc06 | 99.3% (140/141)¹ | 100% | 99.3% | 99.3% | — | **10.8 s / 50.2 s** | US$ 0.00053 |
| Gemini Hydrogen (`~google/gemini-hydrogen-latest`) · detallada | v2² | 99.2% (128/129) | 100% | 99.2% | 100% | — | 4.4 s / 6.1 s | **US$ 0.00512** |

¹ En la primera ejecución Hy4 Flash agotó el timeout (20 s + 1 reintento) en 2 casos; esos 2 se repitieron.
² Hydrogen se evaluó una sola vez, con la versión 2 de las instrucciones (129 casos), para cuidar el presupuesto
(es ~23× más caro); en esa misma versión GLM obtuvo 129/129. El alias `~google/gemini-hydrogen-latest`
resolvía a `google/gemini-4-hydrogen`; como es un alias móvil, para reproducir conviene fijar el id.

Latencias de la tabla: medidas con 8 solicitudes concurrentes durante la evaluación (y dependen de la carga del
proveedor a esa hora). **De punta a punta por HTTP contra la API en Docker** (`evidencia/api_punta_a_punta.json`,
47 casos, 4 concurrentes): **47/47 perfectos, p50 1.1 s, p95 2.0 s, máx. 2.5 s**.

**Análisis**
- **Las instrucciones pesan más que el modelo**: con el mismo GLM, `básica` → `detallada` sube de 65% a 99.5%.
  Lo que más aporta: reglas explícitas de ambigüedad con ejemplos, la `palabra_unidad` literal (la unidad la
  decide el código) y las reglas de correcciones / "lo de siempre" / reclamos.
- **GLM 5.3 Flash** iguala o supera a modelos 3–23× más caros (Haiku 98.6%, Hydrogen 99.2%) y es de los más
  rápidos. Hy4 Flash tiene calidad similar pero razona mucho (≈1,600 tokens de salida) y su p95 de 50 s es
  inaceptable para el servicio. Hydrogen no justifica su costo (US$ 0.005 vs 0.0002 por pedido).
- **Variabilidad**: aunque `temperature=0`, GLM exige razonamiento y no es determinista. En 3 muestras
  independientes: 140, 141 y 140 de 141 (**99.5% promedio**). Los errores cambian entre muestras (P036 "no era
  kola, era naranjita" interpretado como corrección; P044 "galletas" con dos de tres opciones) — son errores de
  interpretación del modelo, no de las reglas. Los errores sistemáticos que sí se repetían (unidades) se
  movieron a código (§1.1): por ejemplo, "50 libras de azúcar" sin palabra de unidad ⇒ no convertible.
- **Costo**: ≈US$ 0.0002 por pedido ⇒ 40 tiendas × 2 pedidos/día ≈ **US$ 0.50 al mes**.
- **Mensaje al cliente** (juez Claude Haiku 5.5, distinto del modelo evaluado): 100%. La primera versión del
  juez (GLM) aprobó 81% y señaló mensajes vagos ("hay productos que no pudimos identificar"); se mejoró la
  plantilla para nombrar los productos **con nombres del catálogo** (opciones del ambiguo, agotado sin
  sustituto, unidad de venta de una cantidad no convertible) y se dio al juez el nombre de cada sku y el día de
  la semana ya calculado (el juez se equivocaba calculando calendarios).

**Historia de la iteración** (todas con GLM): v1 sin `palabra_unidad` 79/84 en dev → v2 con `palabra_unidad`
84/84 en dev y 129/129 con propios → revisión externa (§11) con 12 casos adversariales nuevos → v3 141/141 en la
primera muestra; las muestras repetidas destaparon 2 errores sistemáticos de unidades que se resolvieron en
código.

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
- **MLflow caído**: un hilo revisa `GET /health` de MLflow cada 10 s y, además, `GET /health` de la API
  sondea MLflow en el momento (timeout 1 s) si el último sondeo tiene más de 0.25 s: no hay ventana ciega.
  Si no responde, se desactiva el tracing (`mlflow.tracing.disable()`) y `/health` responde `degradado` con el
  motivo; cuando vuelve, se reconfigura solo (experimento + autolog) sin reiniciar la API. MLflow corre con
  1 worker (SQLite no tolera bien escritores concurrentes). La exportación es asíncrona
  (`MLFLOW_ENABLE_ASYNC_TRACE_LOGGING`) con reintentos HTTP en 0 y timeout de 5 s, así que tampoco bloquea en
  la ventana entre la caída y la detección. La API no depende de que MLflow esté sano en
  `docker compose` (`depends_on: service_started, required: false`).
- Alternativas descartadas: registro síncrono (una caída de MLflow agrega segundos a cada solicitud) y
  `depends_on: service_healthy` (la API no arrancaría sin MLflow).
- El sondeo corre en un hilo con límite real de tiempo: al detener el contenedor, la resolución DNS de `mlflow`
  puede tardar ~7 s ignorando el timeout del socket; con el límite, el primer `/health` responde en <2 s.
- Verificado en `evidencia/resiliencia.json`: con MLflow detenido la API responde 200 en 1.3–1.4 s (llamadas
  reales al modelo), la primera consulta a `/health` ya dice `degradado` (1.7 s), vuelve a `ok` y la traza
  posterior a la recuperación queda en MLflow; también se probó con `docker kill` justo antes de una solicitud.

## 7. Evaluación

- **Conjunto**: 84 casos publicados + 57 propios (`evaluacion/casos_propios.jsonl`, mismo formato). Los
  propios cubren situaciones **fuera del catálogo de problemas**: inyecciones (6), cantidades no convertibles
  (medio fardo, 36 botellas, media docena), docenas, "lo de siempre" cuyo último pedido fue cancelado o sin
  el producto a quitar, suma de agregados al historial, reemplazo de producto ("no era kola, era
  naranjita"), "en vez de", cancelaciones, reclamos, consulta de precio con pedido, formato `x3`, hora de
  corte exacta (13:59 vs 14:00), domingo, crédito exactamente en el límite y por Q50 encima, descuentos en
  el umbral, ambigüedad genérica ("agua pura", "galletas", "jabón", "frijol", "arroz", "café altura"),
  alias por marca ("Vaquita", "Crac") y listas largas; y 12 casos adversariales sugeridos por la revisión
  externa (presentación inexistente, "lo de siempre" con corrección / quitar ambiguo / quitar el sustituto,
  suma de piezas sueltas, cierre de `</mensajes>`, reclamo + pedido, cancelación con productos, rango "2 o 3",
  libras, docena y media, "lo mismo de").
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
- 503 si el modelo no responde tras 1 reintento (timeout 20 s por intento, ~41 s en el peor caso): no se
  inventa un pedido.
- `fecha_hora` debe cumplir exactamente `AAAA-MM-DDTHH:MM` (se rechazan `2026-1-5T9:5`, segundos y offsets).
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
- Fuera de `politicas.md` y no soportado (queda en manos del modelo o termina en revisión): "el doble de lo de
  siempre", "lo del penúltimo pedido", "lo de siempre pero 1 fardo menos" (el modelo no conoce el historial
  para traducirlo a una corrección) y pedidos condicionales ("si no hay, no me mande nada": el sustituto se
  aplica igual).
- El modelo no es perfectamente determinista aunque `temperature=0` (razonamiento obligatorio en GLM): ver la
  muestra repetida en §4.

## 11. Revisión externa (Antigravity · Gemini 4 Neon High)
El código se sometió a una revisión independiente con `agy` (modelo `gemini-4-neon-high`, sólo lectura), en tres
rondas con discusión punto por punto (transcripción en `evidencia/revision_externa/`).

- **Ronda 1** — 7 bugs, 5 grupos de situaciones no cubiertas, 5 riesgos operativos y mejoras de pruebas. Se
  aceptaron y corrigieron casi todos (ver §1.1, §1.2, §2, §3, §6 y §8): pendientes "fantasma" tras correcciones,
  suma de piezas sueltas, `quitar` ambiguo silencioso, clasificación de unidades por subcadena ("50 lb de arroz
  quintal" = 50 quintales), `en_catalogo` ignorado, fecha sin ceros aceptada, ventana ciega de `/health`, SQLite
  con 2 workers, timeouts acumulados, caché no atómica, doble de MLflow en pruebas que sí llamaba a MLflow y
  traza de evaluación partida. Se agregaron 26 pruebas y 12 casos propios.
- **No aceptado** (con justificación): multiplicadores / penúltimo pedido / condicionales (fuera de la política,
  §10), `fecha_hora` con segundos (el contrato fija el formato), `env_file` obligatorio (el enunciado indica
  configurar `.env`) y `/health` asíncrono (riesgo bajo con sondeo de 1 s). El revisor coincidió en que ninguno
  es grave.
- **Ronda 2** — confirmó las correcciones y encontró 2 regresiones introducidas en la ronda 1 (una "palabra de
  unidad" válida seguida de un número se descartaba; quitar un sku borraba un pendiente ambiguo distinto), un
  caso de quitar el sustituto de un agotado pedido explícitamente y que quitar un producto no vendido no
  limpiaba su pendiente. Todo corregido con pruebas.
- **Ronda 3 (revisión final de entregables)** — checklist del enunciado: los 7 puntos **OK**. Señaló
  inconsistencias de documentación (juez por defecto en `config.py`, conteos de pruebas e inyecciones, ejemplo
  del README con Hydrogen, numeración de capturas) y 4 riesgos en las redes de seguridad agregadas al final:
  números en letras antes de la palabra de unidad ("doce sobres de shampoo" ⇒ 12 displays), la presentación
  escrita completa confundida con una medida ("3 de kola de 3 litros"), la medida de un producto contaminando
  al siguiente ("5 libras de frijol y 5 de azúcar"), `/health` de ~7 s por DNS al detener MLflow, y quitar un
  producto no vendido que borraba otro por compartir "cajas". Todo corregido y verificado con el modelo real;
  **115 pruebas**. Las 3 muestras de GLM conservan 140/141/140 (99.5%).
