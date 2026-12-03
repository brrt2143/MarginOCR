# Arquitectura de MarginOCR

Motor local de extracción de marcas en fotografías de páginas de libros.
Sin conexión, sin servicios externos, sin modelos pesados.

## Entrada, revisión y exportación

```text
Android → LocalSend → lsq → publicación atómica en inbox/
Navegador opcional → subida completa → la misma bandeja
    → validar JPEG/PNG y SHA-256 → originals/ + SQLite
    → OCR v0.2 → revisión explícita → exportación CODE
```

- `launcher.py` ejecuta `marginocr start` en primer plano. Comprueba la
  versión de `lsq` y sus puertos. Espera el bloqueo del supervisor OCR,
  la apertura del servidor web y el puerto del receptor antes de mostrar
  la URL. Si cae un componente, cierra los otros. `Ctrl+C`, SIGTERM y
  SIGHUP cierran el conjunto. Los grupos de procesos incluyen al Tesseract del worker.
- `lsq` verifica el tamaño y, cuando el emisor lo proporciona, el SHA‑256.
  Sincroniza el archivo temporal y lo renombra al terminar. Cada foto
  completa se publica por separado, incluso dentro de un lote.
  `publish` sigue disponible para el flujo manual con el receptor de
  escritorio. El CLI conserva el procesamiento y la exportación de JSON.
- `inbox.py` sondea una vez por segundo cuando está libre. Espera tres
  segundos de estabilidad observada y exige formato, bytes y dimensiones
  válidos, con límites de 25 MiB y 48 MP. Ignora temporales, enlaces y
  entradas especiales. Usa descriptores de directorio y comprobaciones de
  identidad antes y después de leer. La estabilidad y la decodificación
  complementan el contrato de publicación atómica.
- El destino bajo un ID de libro fija la asociación. La raíz de la bandeja
  crea trabajos sin libro. La selección del libro activo sirve para la
  interfaz. Una vez asignado, el trabajo conserva ese ID.
- La cola SQLite, con `SHA-256 UNIQUE`, conserva una copia privada antes de
  crear el trabajo. El worker se bloquea con `flock`, reclama trabajos
  pendientes, verifica el SHA-256 del original, ejecuta `pipeline.process_page`
  y guarda el resultado o el error. Al reiniciar recupera los trabajos en ejecución. La revisión y
  la navegación web se ejecutan en otro proceso mientras funciona el OCR.
- `review.py` guarda texto corregido, comentario, página y decisión por región.
  Una versión de revisión detecta formularios obsoletos. El campo del
  motor `confirmed` señala que hubo asociación de OCR. La aprobación humana
  vive en la revisión y es requisito para la exportación web.
- `web.py` sirve las fotos y regiones desde la red local mediante código de
  acceso, sesión y CSRF. `serve` escucha en loopback por defecto, acepta
  una IPv4 concreta para la LAN y ofrece subida solo con `--allow-upload`.
  `start` prefiere la IPv4 privada de la ruta de red local y guarda
  `launcher-auth.json` con permisos 0600. El PIN protege el receptor
  HTTPS de `lsq`. La interfaz web usa HTTP solo para una LAN de confianza.
  La interfaz y sus dependencias Flask/Waitress son optativas.
- CODE usa la bandeja privada en **01 Capturar**, Markdown de citas
  revisadas en **02 Ordenar**, una nota enlazada en **03 Destilar/Libros por
  destilar** y elaboración manual en **04 Expresar**. La ruta de bóveda se
  indica al lanzar la interfaz. La exportación usa escritura atómica,
  impide enlaces simbólicos de destino y preserva el contenido ajeno al
  bloque generado. Los originales permanecen en el almacén local.

[Instalación y flujo](../README.md) · [Evaluación de LocalSend](INTEGRACIONES.md)

## Flujo del motor v0.2

```
fotografía (JPG/PNG original, nunca modificado)
   │  io.load_bgr
   ▼
preprocess.working_image      escala a lado máximo 1600 px (devuelve factor)
   │
   ▼
deskew.deskew                 Hough probabilístico, mediana de ángulos,
   │                          corrige ±12° como máximo, conservador
   ▼
ocr.ocr_words                 Tesseract (spa+eng), TSV → Word(id, text, bbox, conf, line_id)
   │
   ├─► highlights.detect_highlights    HSV por familias (amarillo, naranja, verde, rosa)
   ├─► underlines.detect_underlines    bandas entre renglones (lápiz/bolígrafo)
   └─► marks.detect_marks              círculos (contornos circulares) y marcas de margen
   │
   ▼
associate.associate           asigna palabras a regiones, orden de lectura,
   │                          agrupación multilínea, marca `confirmed`
   ▼
contract.BookResult           contrato de datos versionado (ver docs/CONTRATO_DATOS.md)
   │
   ├─► export_json.dump_book    JSON al disco
   ├─► export_md.export_book    nota Markdown por libro en bóveda Obsidian
   │                            (deduplicación por id, adjuntos, escritura atómica)
   └─► diagnose.save_diagnosis  imagen de diagnóstico con regiones y palabras
```

## Módulos

| Módulo | Responsabilidad | Notas |
|---|---|---|
| `contract.py` | Dataclasses del contrato 1.0 (Word, Region, PageResult, BookResult) | Fuente única del formato |
| `io.py` | Carga/guardado de imágenes; nunca sobrescribe el original | |
| `preprocess.py` | Escala de trabajo e igualación de iluminación | |
| `deskew.py` | Estimación y corrección de inclinación | Máx ±12°, si no, no rota |
| `ocr.py` | Tesseract local + agrupación en líneas | No envía nada fuera |
| `highlights.py` | Resaltadores por rangos HSV + clasificación de tono | Amarillo, naranja, verde, rosa |
| `underlines.py` | Subrayados lápiz/bolígrafo | Ver técnica abajo |
| `marks.py` | Círculos (circularidad de contornos) y manchas de margen | Experimental |
| `associate.py` | Región ↔ palabras, orden de lectura, multilínea | Palabras reclamadas: cada palabra pertenece a una sola marca |
| `eval.py` | Precisión/recall sobre GT sintética | Orientada a GT: una región fusionada puede cubrir varias GT |
| `export_json.py` | Serialización ida y vuelta del contrato | |
| `export_md.py` | Nota Obsidian por libro, idempotente | Sin duplicados por `quote_id` |
| `diagnose.py` | Superposición de regiones y palabras para revisión humana | |
| `synth.py` | Páginas sintéticas reproducibles (semilla) | NO mide precisión en fotos reales |
| `cli.py` | Comandos: process, export, synth, eval-synth | |

## Técnica de subrayados (la más delicada)

1. Binarización adaptativa sobre iluminación normalizada (`preprocess.normalize_illumination`).
2. Supresión de texto: bandas por renglón OCR (`_line_band_mask`), de minX a maxX,
   incluido un margen de 2 px por debajo (la tinta rebasa la caja declarada) y los
   huecos entre palabras (las serifas de la línea base se conectan entre palabras).
3. Apertura morfológica horizontal ( kernels 22×1 y 14×2 ) sobre lo que queda:
   los huecos entre renglones, donde viven los subrayados.
4. Componentes conectados con filtros de forma: longitud mínima, delgadez (w/h ≥ 4),
   altura máxima, no-tabla (rayas verticales), no-borde de página.
5. Anclaje a texto: el trazo debe tener palabras encima con solape en X y hueco
   razonable. Descarta arrugas, sombras y arcos sueltos en zonas vacías.
6. Clasificación lápiz/bolígrafo con estadísticas de los píxeles del trazo:
   azul dominante o muy oscuro → bolígrafo; gris medio → lápiz.

Mejora futura asignada a Grok: transformada de Hough para trazos inclinados.

## Decisiones de diseño

- **Detectores desacoplados**: cada tipo de marca es un módulo independiente
  que devuelve `Region`; el orquestador solo los suma y pasa por `associate`.
- **Sin reentrenamiento ni modelos pesados**: OpenCV clásico + Tesseract.
  Objetivo hardware: i5-9500T, 16 GB RAM, sin GPU dedicada.
- **Palabras reclamadas**: una palabra solo puede pertenecer a una marca
  (prioridad: resaltado > subrayado > círculo > margen). Evita citas duplicadas.
- **`confirmed` exige OCR**: en la salida del motor, una región así tiene palabras
  asociadas con texto no vacío. Las marcas sin OCR quedan en el JSON
  para revisión manual, no viajan a la nota.
- **Originales intocables**: la imagen nunca se modifica; el diagnóstico
  y los adjuntos son copias.

## Puntos de extensión

- Nuevos tipos de marca: nuevo módulo detector → añadirlo en
  `pipeline.process_page` → ampliar `PRIORITY` y `_words_for` en `associate.py`.
- Nuevos colores de resaltador: añadir rangos en `highlights.COLOR_RANGES`
  y clase de tono en `classify_hue`.
- Otro motor OCR: implementar la misma interfaz de `ocr_words` (lista de `Word`).
- Corrección manual: `Region.confirmed` y `word_ids` son editables; el
  exportador solo lee el JSON (ver docs/CONTRATO_DATOS.md).
