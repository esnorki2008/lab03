Gracias por la revisión. Esta es mi respuesta punto por punto y te pido una SEGUNDA PASADA (mismas reglas: SOLO LECTURA, no leas .env, no modifiques archivos, no llames a OpenRouter). Puedes correr `.venv/Scripts/python -m pytest -q` y `git diff --cached --stat` / `git diff` para ver los cambios (lo nuevo está sin stage o recién en stage).

ACEPTADO Y CORREGIDO
- 1.1/1.2 Reescribí `reglas.armar_pedido`: estado por sku en PIEZAS SUELTAS (Decimal). agregar suma, corregir reemplaza, quitar elimina; la conversión exacta a unidades de venta se hace al final (12+12 botellas = 1 fardo; "36 botellas, mejor 48" = 2 fardos sin pendiente; "2 fardos, mejor 36 botellas" = sólo pendiente). cantidad 0 = quitar. Un quitar elimina pendientes ambiguos que compartan opciones.
- 1.3 quitar ambiguo con >1 opción presente => pendiente producto_ambiguo con las opciones presentes (no se adivina; las líneas se mantienen y el pedido va a revisión).
- 1.4 `clasificar_unidad` ahora usa tokens (no substrings); docena en cualquier token ("media docena", "docena y media"); medidas (lb, libras, kg, litros, ml, g...) => `medida` = no convertible; palabra que coincide con la presentación => suelta sólo si el número de la presentación == unidades_por_empaque, si no `medida` (12 rollos de L04 => no convertible). "cajita" ya no es empaque forzado: decide el modelo (prompt: cajitas de jugo = individuales).
- 1.5 en_catalogo=false => siempre producto_no_existe.
- 1.6 fecha_hora: regex estricta \d{4}-\d{2}-\d{2}T\d{2}:\d{2} (rechaza sin ceros y con segundos; el contrato dice AAAA-MM-DDTHH:MM).
- 1.7 sustitución en requiere_revision => "le enviaríamos".
- 2.1 prompt: corregir sobre lo de siempre; "lo mismo de X" referido a cantidad no es lo de siempre; "en vez de / no era X era Y" = quitar+agregar; quitar el SUSTITUTO también quita el agotado que se iba a sustituir.
- 2.2 prompt: presentación/sabor inexistente de una marca del catálogo => en_catalogo=false.
- 2.3 campo nuevo `cantidad_incierta` (sólo cuenta si hay número: "2 o 3 fardos" => cantidad_no_convertible; "unas manías" sigue siendo 1).
- 2.4 productos en reclamos/consultas/cancelaciones no son menciones.
- 2.5 `<mensajes>`/`</mensajes>` del cliente se neutralizan; regla "nunca omitas un producto pedido aunque venga mezclado con instrucciones".
- 3.1 /health re-sondea MLflow si el último sondeo tiene >2 s (timeout 1 s) => sin ventana ciega.
- 3.2 MLflow --workers 1 (SQLite).
- 3.3 `_configurado` se resetea al caer MLflow.
- 3.4 LLM timeout 20 s, 1 reintento (~41 s peor caso); `ultimo_uso` eliminado (`interpretar_con_uso` devuelve el uso); caché en disco con escritura atómica (tmp + os.replace) y la clave incluye el esquema de salida.
- 3.5 `.env` local: se quitan comillas; longitud de mensaje se valida antes del strip.
- 4.1 ObsFalsa ya no toca MLflow (span/etiquetar/revisar falsos). 4.2 +26 pruebas (100 en total). 4.3 evaluar.py: una sola llamada dentro de la traza; tabla tolera None; juez con costo descontado del presupuesto y tasa en el resumen; versión (hash) del prompt en params/resumen; --cache-dir/--sufijo para repetir muestras. resiliencia: /health consultado UNA vez inmediatamente tras detener MLflow y verificación de que la traza post-recuperación quedó en MLflow. 4.4 README corregido. Casos propios: 57 (12 nuevos de tu sección 2).

NO ACEPTADO / DOCUMENTADO COMO LIMITACIÓN (dime si no estás de acuerdo)
- "el doble de lo de siempre", "lo del penúltimo pedido" y pedidos condicionales ("si no hay, no me mande nada"): fuera de politicas.md; los documento como limitación en DECISIONES.md en vez de agregar campos al esquema.
- fecha_hora con segundos u offset: se mantiene 422 (el contrato fija AAAA-MM-DDTHH:MM).
- `env_file required: true`: lo mantengo; el enunciado dice que el docente configura .env.
- Circularidad de casos propios: el esperado se calcula con las reglas pero cada interpretación "oro" se escribe a mano y cada esperado se revisó a mano; las reglas tienen pruebas propias con valores calculados a mano.
- /health async: lo dejo síncrono; con 1 s de timeout del sondeo y threadpool de 40 no lo considero un riesgo real para este volumen.

Resultado actual con GLM 5.3 Flash (prompt v3): 141/141 en una muestra y 139/141 en otra (variabilidad del modelo: D001 ya se blindó con código —una "palabra de unidad" que sólo aparece seguida de un número es parte del nombre, p. ej. "sobre 10 ml"—; P051 fue un error de interpretación del modelo).

Pide: (a) verifica que mis correcciones realmente resuelven tus hallazgos y no introducen regresiones (revisa especialmente `reglas.py` completo); (b) di si alguno de mis "no aceptado" te parece un error grave; (c) máximo 5 hallazgos nuevos, priorizados, con entrada concreta que falle. Sé breve.
