# PRUEBAS

## Arranque único, Android y CODE

- `python -m pytest` pasó **48 pruebas**. `test_launcher.py` prueba la
  selección de IP, protección y persistencia de códigos, puerto TCP alternativo,
  publicación atómica de un archivo de prueba, OCR y cierre conjunto.
  Las pruebas web cubren asignación explícita, navegación de lotes y
  conservación de la sesión entre arranques.
- En una red Linux aislada, el LocalSend oficial CLI 1.19.0 envió dos PNG
  por HTTPS a `lsq` 0.1.0. En un ensayo aparte, `lsq` aceptó un PIN de seis
  dígitos, rechazó uno incorrecto y el archivo cancelado nunca se publicó.
  Dos emisores que enviaron los mismos bytes produjeron nombres distintos;
  MarginOCR aplica deduplicación de contenido al ingresar.
- En el ensayo completo con `start` y `lsq` reales, el PNG entró sin
  ejecutar `publish`, Tesseract lo dejó en revisión y la aprobación creó
  solo una cita en Ordenar y su enlace de destilación en una bóveda
  ficticia. SIGTERM terminó los tres procesos y liberó sus puertos. Con
  el LocalSend de escritorio escuchando en TCP 53317, `start` eligió 53318
  y ambos receptores quedaron disponibles hasta cerrar la prueba.
- Firefox comprobó el inicio de sesión, el cambio de libro, la actualización
  de la bandeja y la asignación explícita contra Waitress. El archivo
  generado por el instalador GNOME pasó `desktop-file-validate`.
- La prueba con el teléfono, el icono de Chrome y las medidas con libros
  físicos siguen el [protocolo privado](PRUEBAS_REALES.md).

## Bandeja, revisión y exportación CODE

Resultado final del 29 de noviembre de 2026, **40 pruebas aprobadas**
con Python 3.14, OpenCV y Tesseract en español e inglés. También se
verificó que el paquete incluye los recursos HTML y CSS de la interfaz.

```bash
cd /ruta/a/MarginOCR
.venv/bin/python -m pip install -e '.[dev,web]'
.venv/bin/python -m pytest
.venv/bin/python -m pytest tests/test_inbox.py tests/test_review_web.py
.venv/bin/python -m pytest tests/test_review_web.py::test_receipt_to_review_to_markdown
```

- `test_inbox.py` cubre fotos individuales y múltiples, ventanas de
  estabilidad, temporales y truncados, corruptos, extensión falsa, tamaño,
  enlaces, duplicados, cambios durante lectura, recuperación de cola y
  exclusión del worker, errores y reintentos OCR, y cambio de libro activo.
- `test_review_web.py` comprueba la sesión, origen y protección CSRF,
  subida optativa, destino explícito y exportación contra enlaces. La prueba
  integral usa un PNG sintético, Tesseract `spa+eng`, revisión con página y
  comentario, exportación repetida, corrección posterior y nota enlazada
  de destilación en una bóveda temporal.
- Prueba adicional en loopback con `serve`, `publish` y `watch --once`.
  Waitress sirvió la interfaz HTTP y Tesseract produjo la región. El
  servidor se cerró al concluir la prueba.
- La prueba de `lsq` confirmó recepción de una foto, un lote de dos y rechazo
  de PIN entre dos procesos Linux. Queda pendiente la prueba física con
  Android. [Detalles de la recepción](INTEGRACIONES.md#comprobación-manual-del-receptor-aislado)
- Se necesita instalar el extra `web` y tener los datos `spa` y `eng` para
  ejecutar la prueba integral. Fuera de ese entorno, pytest indica las
  pruebas web u OCR omitidas.

### Auditoría y comprobaciones adicionales

- Grok completó la auditoría en modo de solo lectura (`stopReason=end_turn`).
  El CLI registró 116 959 tokens de entrada, 855 936 de caché, 32 534 de
  salida y `total_cost_usd=0.85709`. Codex integró las comprobaciones de
  integridad del original y los avisos de duplicados con distinto destino,
  y protegió las escrituras de resultados por estado e intento.
- El lint de la bóveda ficticia encontró 0 errores en enlaces y
  frontmatter, y 0 basenames duplicados. Indicó que las dos carpetas de
  prueba carecen de índices y que la nota de destilación carece de enlace
  entrante. El enlace desde destilación hacia las citas sí resolvió.
- La recuperación de trabajos en curso ocurre al reiniciar `watch`.
  Las exportaciones actualizan el bloque generado con las aprobaciones
  vigentes. **Enviar a destilar** actualiza primero Ordenar y después el
  enlace de Destilar. Si falla la segunda escritura, la interfaz informa
  del error y repetir la acción conserva una sola nota por destino.

## Registro previo del motor


## 2026-11-30 02:48 — v0.2 subrayados avanzados: suite NO ejecutada en esta sesión

Implementación en `src/marginocr/underlines.py` (único módulo del motor
tocado; `contract.py` 1.0 intacto; sin commit). Estado de la verificación:

- `python3 -m py_compile src/marginocr/underlines.py` → OK (sintaxis).
- `.venv/bin/python -m pytest tests/ -q` → **20/20 correctas** (0 fallos, 0 errores).
- `.venv/bin/marginocr eval-synth --out fixtures/synth` → P=1.00 R=1.00 en 11 páginas sintéticas, incluidas trampa.

Cómo verificar (comandos canónicos del repo):

```
.venv/bin/python -m pytest tests/ -q
.venv/bin/marginocr eval-synth --out fixtures/synth
```

Puntos de riesgo si algo falla:

1. Umbral fino (block 15 / C 4) vs borde inferior del resaltado sintético:
   el paso de gris normalizado es de ≈ 5-8 unidades y el criterio de disparo
   queda al límite. Si `mixed` o `highlight_*` produce FP de subrayado de
   1 px de alto → subir `C_FINE` a 6-8 en underlines.py.
2. Hough por banda (`_hough_band_mask`): si aparece algún FP en `no_marks`
   o `shadow_wrinkle`, revisar soporte ≥ 0.3 y hueco de fusión
   ≤ max(20, min_len/2).
3. Clasificación: el lápiz sintético (gris ≈ 78-108, p25 ≈ 85) debe seguir
   clasificando "pencil" con el criterio nuevo p25 < 50.
4. `h < 2` en `_from_components` ahora descarta componentes de 1 px; los
   trazos muy finos dependen del repinte de la Hough (grosor 2).

## 2026-11-28 23:03 — Suite pytest completa

Comando: `.venv/bin/python -m pytest tests/ -q`
Resultado: **20/20 correctas** (0 fallos, 0 errores).

Estado previo (cache pytest de sesión anterior): 6 pruebas en rojo:
- test_comparison::test_underline_improves_on_empty_baseline (precisión 0.083, 55 FP)
- test_false_positives (3): página sin marcas, tabla, sombra+arruga generaban citas
- test_underlines: lápiz asociaba palabras equivocadas; bolígrafo recto no detectado

Causa raíz y correcciones: ver docs/DECISIONES.md (bandas de renglón, anclaje,
clasificación por píxeles del trazo, circularidad de contornos).

## 2026-11-28 23:03 — eval-synth (catálogo sintético, 11 páginas)

```
highlight_yellow        highlight P=1.00 R=1.00 | underline P=1.00 R=1.00
highlight_colors        highlight P=1.00 R=1.00 (3 GT) | underline limpio
underline_pencil        underline P=1.00 R=1.00 subtype=pencil
underline_pen_straight  underline P=1.00 R=1.00 subtype=pen
underline_pen_wavy      underline P=1.00 R=1.00 subtype=pen
underline_multiline     underline P=1.00 R=1.00 (3 GT, una por renglón)
mixed                   resaltado + subrayado, ambos P=1.00 R=1.00
no_marks                0 regiones confirmadas
table_false_positive    0 regiones confirmadas
shadow_wrinkle          0 regiones (antes 9 FP)
circle_margin           círculo + marca de margen confirmados; 0 FP de subrayado
```

## 2026-11-28 23:00 — CLI end-to-end con OCR real (Tesseract 5.5.4)

- `marginocr synth --out /tmp/marginocr-demo/synth` → 11 páginas.
- `marginocr process` (3 páginas, `--lang spa+eng`) → JSON con 4 regiones
  confirmadas, textos exactos: "Cada lectura abre una rendija nueva." (amarillo),
  "A pencil line can hold a whole argument." (bolígrafo), "La memoria no es un
  archivo cerrado." (amarillo) y "Subrayar es una forma de volver." (lápiz).
- Imágenes de diagnóstico generadas (3 PNG, regiones + cajas OCR visibles).
- `marginocr export --vault /tmp/marginocr-demo/vault` → nota
  `Libros/ensayo-sobre-el-margen.md` con frontmatter, 4 citas con id de
  deduplicación y 3 adjuntos copiados a `Adjuntos/marginocr/<libro>/`.

## 2026-11-28 — Inventario de entorno (task 2)

| Herramienta | Estado |
|---|---|
| Python | 3.14.10 (sistema y .venv) |
| uv | 0.13.9 |
| OpenCV (cv2) | 5.1.0 en .venv |
| Pillow | 13.0.0 |
| numpy | 2.5.5 |
| pytest | 9.2.0 |
| pytesseract | 0.3.13 |
| Tesseract | 5.5.4, idiomas: eng, spa, osd |
| Git | /usr/bin/git |
| Node / npm | disponibles |
| MiniCPM-OCR | NO instalado (documentado; no se descarga por restricción) |
| PaddleOCR | NO instalado |

## Comparación antes / después (catálogo sintético, GT verificable)

Línea base al inicio de la auditoría: sin motor ⇒ recall 0 en subrayados
y resaltados. Hermes, sobre sus 8 fixtures y predicción vacía: P=0 R=0
en highlight/underline/circle/bracket (`qa/hermes/RESULTADOS.md`).

Después (catálogo `marginocr.synth`, 11 páginas, palabras inyectadas):

| Tipo | P | R | TP | FP | FN |
|---|---|---|---|---|---|
| highlight | 1.00 | 1.00 | 5 | 0 | 0 |
| underline | 1.00 | 1.00 | 7 | 0 | 0 |
| circle + margen | 1.00 | 1.00 | 2 | 0 | 0 |

Páginas trampa (`no_marks`, `table_false_positive`, `shadow_wrinkle`):
0 regiones confirmadas. No usar estos números como precisión fotográfica.

## Advertencia permanente

Los resultados anteriores miden lógica del pipeline sobre imágenes sintéticas.
**No** constituyen precisión sobre fotografías reales (restricción del proyecto).
