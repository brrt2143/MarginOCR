# MarginOCR

Extrae exclusivamente los fragmentos **marcados** (resaltados, subrayados,
círculos y marcas de margen) en fotografías de libros físicos y los exporta
a Markdown para Obsidian.

OpenCV y Tesseract procesan las fotos en el equipo. El flujo de recepción,
revisión y exportación ya funciona con imágenes sintéticas. Queda pendiente
medir la precisión con fotografías de libros físicos. [Pendientes](docs/PENDIENTES.md)

## Instalación local

Se necesitan Python 3.11 o posterior y Tesseract con `spa` y `eng`. En el
equipo de destino ya están instalados, junto con LocalSend para Linux.
Reutiliza el entorno virtual si existe.

```bash
cd /ruta/a/MarginOCR
test -x .venv/bin/python || python -m venv .venv
.venv/bin/python -m pip install -e '.[dev,web]'
tesseract --list-langs
```

## Primera prueba desde Android

Instala el receptor verificado una vez. El script reutiliza `lsq` 0.1.0 si
ya está disponible o instala el binario comprobado por SHA‑256 en `.venv`.

```bash
cd /ruta/a/MarginOCR
scripts/install-lsq
.venv/bin/marginocr start --demo-vault
```

1. Conecta ambos equipos a la misma Wi‑Fi privada. El comando muestra la
   URL de revisión y, si `qrencode` está instalado, un QR solo con la URL.
   También muestra el puerto TCP de recepción. Si LocalSend ocupa 53317,
   MarginOCR usa 53318.
2. Abre la URL en Android e introduce el **código web**. Crea o selecciona
   el libro activo. Toma las fotos con la cámara, compártelas con LocalSend
   de Android, elige **MarginOCR** e introduce el **PIN de LocalSend**.
   Si la cámara guarda HEIC, selecciona JPEG para este flujo.
3. Abre la fotografía cuando esté lista para revisar. Las fotos de LocalSend
   llegan **Sin asignar** y se pueden vincular con **Asignar a [libro]** o
   eligiendo otro libro. Confirma página, corrige el texto y aprueba o
   rechaza cada región. Usa **Guardar y ver siguiente** para un lote.
4. En la bandeja, **Exportar a Obsidian** guarda las citas aprobadas en la
   bóveda ficticia `~/.local/share/marginocr/boveda-prueba/`. **Enviar a
   destilar** escribe el enlace desde la cola de libros. `Ctrl+C` cierra
   receptor, OCR e interfaz.

El PIN y el código web se conservan en el directorio de datos. La sesión
del navegador puede sobrevivir al reinicio si conserva su cookie y la
dirección se mantiene. Si la detección elige otra interfaz, indica
`--host IPv4`. `--port` cambia el puerto web y `--receiver-port` el puerto
TCP de LocalSend. Usa `--allow-upload` para habilitar la subida opcional.
[Puertos y compatibilidad](docs/INTEGRACIONES.md)

### Accesos directos

En GNOME, instala el acceso directo preparado y busca **MarginOCR** en
Actividades. Se abre una terminal con la URL y los códigos y se usa la
bóveda ficticia.

```bash
cd /ruta/a/MarginOCR
scripts/install-gnome-launcher
```

En Chrome para Android, abre la URL y selecciona **Más → Instalar y crear
acceso directo → Crear acceso directo**. El icono abre el sitio en Chrome
mientras MarginOCR esté en marcha. Si cambia la IP o el puerto, crea el
acceso directo con la nueva URL. En HTTP de LAN se comprueba el acceso
directo del navegador. Una PWA instalable requeriría un contexto seguro.
[Chrome para Android](https://support.google.com/chrome/answer/15085120?co=GENIE.Platform%3DAndroid&hl=es) ·
[Requisitos de una PWA](https://developer.mozilla.org/en-US/docs/Web/Progressive_web_apps/Guides/Making_PWAs_installable)

El [protocolo con fotos reales](docs/PRUEBAS_REALES.md) prepara una prueba
de envío individual, lote, corte, duplicados y exportación CODE. La
[recepción manual con el LocalSend de escritorio](docs/INTEGRACIONES.md#flujo-con-la-aplicación-oficial)
sigue disponible como alternativa.

## Datos y exportación

La entrada supervisada está en `~/.local/share/marginocr/inbox/`. El proceso
valida JPEG/PNG de hasta 25 MiB y 48 megapíxeles. Conserva el archivo recibido
y una copia privada por SHA-256 en `originals/`. SQLite conserva la cola, los
rechazos y las revisiones. Una misma imagen conserva su primera asignación.
Los errores de OCR se pueden reintentar desde la ficha de la foto y los
archivos rechazados se vuelven a evaluar si se reemplazan o completan.

Si quieres elegir otra carpeta de exportación, inicia con `start --vault RUTA`.
Las acciones explícitas escriben citas aprobadas en
`02 Ordenar/` y el enlace de destilación en `03 Destilar/Libros por destilar/`.
Puedes editar fuera de la sección delimitada por MarginOCR en la nota.
`01 Capturar` corresponde a la bandeja local y `04 Expresar` al trabajo
posterior en Obsidian. El flujo web exporta solo Markdown. La interfaz usa
HTTP local, por lo que debe habilitarse solo en una red de confianza.
[Arquitectura y límites](docs/ARQUITECTURA.md)

## CLI del motor

Generar páginas sintéticas reproducibles (para probar, no sustituyen fotos reales):

```bash
.venv/bin/marginocr synth --out fixtures/synth
```

Procesar fotografías y exportar a JSON + imagen de diagnóstico:

```bash
.venv/bin/marginocr process foto1.jpg foto2.jpg \
    --title "El libro" --author "Autora" \
    -o salida/libro.json \
    --diagnose salida/diag \
    --lang spa+eng
```

Las imágenes originales no se modifican. El diagnóstico guarda
`<nombre>-diag.png` junto al JSON indicado.

Para el uso manual del CLI, revisa el JSON antes de exportarlo. Este comando
usa el campo `confirmed` del JSON y copia adjuntos. Usa la interfaz de
revisión para publicar citas aprobadas en CODE.

```bash
.venv/bin/marginocr export salida/libro.json --vault /ruta/a/boveda
```

Escribe `Libros/<slug>.md` y copia los adjuntos a `Adjuntos/marginocr/<libro>/`.
Reexportar el mismo libro añade solo fragmentos nuevos (idempotente).

Evaluar los detectores sobre el catálogo sintético:

```bash
.venv/bin/marginocr eval-synth --out fixtures/synth
```

## Formato de salida

- **JSON**: contrato versionado `schema_version: 1.0` — detallado en
  [docs/CONTRATO_DATOS.md](docs/CONTRATO_DATOS.md).
- **Markdown**: una nota por libro con frontmatter, citas por página,
  tipo de marca e imagen original enlazada.
- **Diagnóstico**: PNG con regiones (color por tipo/subtipo) y cajas OCR.

## Pruebas

```bash
.venv/bin/python -m pytest
```

La suite incluye una prueba integral con Tesseract y una bóveda ficticia.
[Pruebas y resultados](docs/PRUEBAS.md)
Los datos sintéticos prueban la lógica del pipeline, **no** miden precisión
sobre fotografías reales.

## Limitaciones conocidas (MVP)

- Los subrayados muy inclinados o discontinuos aún necesitan validación con fotos reales.
- Círculos: detector experimental, sensible a fotografía real.
- Resaltadores pálidos o poco comunes pueden quedar como `unknown`.
- La revisión se realiza en el navegador. Android usa la cámara y LocalSend.

## Desarrollo abierto

El [roadmap](docs/ROADMAP.md) identifica ocho entregas acumulativas. La
primera reúne las funciones que ya existen. Las mejoras y explicaciones
posteriores documentan su evidencia y sus límites. La versión estable
requiere pasar la [prueba física con Android](docs/PRUEBAS_REALES.md).

## Documentación

- [docs/ARQUITECTURA.md](docs/ARQUITECTURA.md) — diseño del motor.
- [docs/CONTRATO_DATOS.md](docs/CONTRATO_DATOS.md) — formato de datos ampliable.
- [docs/ESTADO.md](docs/ESTADO.md), [docs/PRUEBAS.md](docs/PRUEBAS.md),
  [docs/PENDIENTES.md](docs/PENDIENTES.md), [docs/DECISIONES.md](docs/DECISIONES.md).
- [docs/REFERENCIAS.md](docs/REFERENCIAS.md) — licencias de repos de referencia.
- [docs/INTEGRACIONES.md](docs/INTEGRACIONES.md) — LocalSend, puertos, seguridad y receptor opcional.
- [docs/ROADMAP.md](docs/ROADMAP.md) — hitos y pruebas pendientes.
- [docs/PRUEBAS_REALES.md](docs/PRUEBAS_REALES.md) — piloto privado desde Android y pauta para medir OCR.
- [docs/HANDOFF.md](docs/HANDOFF.md) — continuación para el siguiente agente.
- Bóveda ficticia: `fixtures/obsidian-vault/`.

## Licencia

MIT. Código propio; sin código copiado de repos sin licencia compatible.
