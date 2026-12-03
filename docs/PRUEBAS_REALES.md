# Piloto con fotos de Android

Este protocolo comprueba la recepción desde el teléfono y mide la calidad del
OCR por separado. La ejecución con fotografías de libros queda pendiente.

## Preparar un entorno privado

Usa una Wi‑Fi de confianza. Si LocalSend de escritorio ocupa 53317, el
arranque elige 53318. Crea un directorio temporal dedicado para fotos, estado, métricas
y bóveda ficticia. Guarda su ruta para volver a arrancar con los mismos datos.

```bash
cd /ruta/a/MarginOCR
.venv/bin/python -m pip install -e '.[dev,web]'
scripts/install-lsq
MARGINOCR_PILOTO=$(mktemp -d -t marginocr-piloto.XXXXXX)
install -d -m 700 "$MARGINOCR_PILOTO/mediciones" "$MARGINOCR_PILOTO/control"
printf 'Directorio del piloto: %s\n' "$MARGINOCR_PILOTO"
printf 'foto\tlibro\tpagina\tmarca\tcita_esperada\tcondiciones\n' \
  > "$MARGINOCR_PILOTO/mediciones/referencia.tsv"
.venv/bin/marginocr start --data-dir "$MARGINOCR_PILOTO" --demo-vault
```

Abre en Android la URL que imprime el comando e inicia sesión con el código
de la interfaz. LocalSend solicita el PIN del receptor. Crea dos libros de
prueba, **Piloto A** y **Piloto B**, para comprobar el destino de las capturas.
La exportación del piloto apunta a `boveda-prueba/` bajo el directorio temporal.

## Preparar las fotografías y la referencia

- Empieza con dos hojas impresas con texto propio. Resalta en una la frase
  `El margen conserva una idea` y en la otra `Esta cita debe quedar fuera`.
  Anota en la referencia el texto exacto, el número de página y la marca.
- Toma 8–10 fotografías JPEG o PNG entre esas hojas y páginas de dos libros
  que quieras probar. Incluye texto en español e inglés si puedes.
  Usa al menos un resaltador claro, un resaltador oscuro, lápiz, bolígrafo,
  círculo, una marca que abarque varios renglones y una página sin marcas.
  Repite una página con sombra o inclinación para medir el efecto de la toma.
- Completa `referencia.tsv` antes de mirar el resultado del OCR. Usa un ID
  por foto y una fila por cita marcada. Para la página sin marcas usa una
  fila con la cita vacía. Conserva las fotos, la referencia y los
  diagnósticos fuera de Git y de cualquier bóveda sincronizada.

## Comprobar Android, la cola y los accesos

| Caso | Resultado esperado |
| --- | --- |
| Descubrimiento y PIN | LocalSend para Android encuentra **MarginOCR**. Un PIN incorrecto falla sin crear trabajo. Con el PIN correcto, envía una foto. |
| Envío individual y lote | La bandeja recibe una foto y luego un lote de tres. Cada archivo completo aparece una vez y conserva sus bytes. El OCR llega a revisión sin ejecutar `publish`. |
| Cancelación | Cancela otro lote antes de que acabe. Las fotos que ya terminaron pueden aparecer. La foto interrumpida no genera un trabajo. Repite el caso si terminó antes de poder cancelar. |
| Duplicado | Reenvía el mismo archivo sin editarlo ni volver a fotografiar la página. Conserva el identificador y el libro del primer trabajo. |
| Cambio del libro activo | Selecciona **Piloto A**, inicia un envío y selecciona **Piloto B** en otra sesión mientras se transmite. La foto llega **Sin asignar**. Selecciona **Piloto A** explícitamente al revisarla y confirma que la asociación se mantiene al cambiar de libro de nuevo. |
| Reinicio | Cierra el proceso con `Ctrl+C` y vuelve a arrancar usando el mismo directorio de datos. Los originales, trabajos y revisiones siguen ahí. Usa el PIN y código que muestre el nuevo arranque. |
| Acceso GNOME | Detén el piloto, abre el lanzador de GNOME siguiendo el README y verifica que inicia MarginOCR y muestra URL y PIN en la terminal. Cierra el lanzador antes de reanudar el piloto aislado. |
| Icono de Android | Con Chrome abierto en la URL del piloto, toca **Más → Instalar y crear acceso directo → Crear acceso directo**. Abre desde el icono y comprueba que carga la bandeja con MarginOCR en marcha. |

El icono de Android abre la URL guardada en Chrome. Comprueba que la IPv4 y el
puerto coinciden después de reiniciar. Si la dirección cambia, crea el acceso
directo con la nueva URL. Una PWA instalable requiere un contexto seguro y
queda fuera de esta prueba en HTTP de LAN. [Accesos directos de Chrome](https://support.google.com/chrome/answer/15085120?co=GENIE.Platform%3DAndroid&hl=es) · [Requisitos de una PWA](https://developer.mozilla.org/en-US/docs/Web/Progressive_web_apps/Guides/Making_PWAs_installable)

Para contrastar bytes, copia por USB el archivo exacto del teléfono a
`control/`, sin edición ni conversión, y compara su SHA‑256 con el de un
original recibido. Ejecuta esta comprobación en una segunda terminal.

```bash
read -rp 'Directorio temporal del piloto: ' MARGINOCR_PILOTO
read -rp 'Nombre del archivo copiado a control/: ' MARGINOCR_CONTROL
sha256sum -- "${MARGINOCR_PILOTO:?}/control/${MARGINOCR_CONTROL:?}"
find "$MARGINOCR_PILOTO/originals" -maxdepth 1 -type f -exec sha256sum -- {} +
```

## Comprobar CODE en la bóveda ficticia

1. `01 Capturar` corresponde a los originales y la cola local. Antes de
   exportar, comprueba que la bóveda ficticia aún no contiene notas.
2. Corrige una cita de la hoja de control, apunta el número de página y
   añade un comentario breve. Aprueba esa cita y rechaza la de la segunda
   hoja. Asigna ambas fotos a **Piloto A** y guarda las revisiones.
   Selecciona el libro y pulsa **Exportar a
   Obsidian** dos veces. `02 Ordenar` debe contener una nota con una sola
   copia de la cita aprobada, su página y el comentario.
3. Pulsa **Enviar a destilar**. Abre la nota bajo `03 Destilar/Libros por
   destilar` y comprueba que su enlace apunta a la nota de citas.
   `04 Expresar` queda como trabajo manual.
4. Desde el shell del piloto, o después de volver a introducir la ruta
   temporal en otra terminal, comprueba las notas y la ausencia de imágenes.

```bash
MARGINOCR_BOVEDA="${MARGINOCR_PILOTO:?}/boveda-prueba"
find "$MARGINOCR_BOVEDA" -type f -print
rg -nF -- 'El margen conserva una idea' "$MARGINOCR_BOVEDA/02 Ordenar"
rg -nF -- 'Esta cita debe quedar fuera' "$MARGINOCR_BOVEDA"
```

La primera búsqueda debe mostrar una coincidencia y la segunda debe
terminar con código 1, que indica ausencia de coincidencias.

## Medir el OCR antes de corregir

Para aislar el motor de la transferencia puedes ejecutar `process` sobre una
de las fotografías conservadas. Copia la ruta completa de ese original.

```bash
read -rp 'Original del piloto: ' MARGINOCR_ORIGINAL
cd /ruta/a/MarginOCR
time .venv/bin/marginocr process "${MARGINOCR_ORIGINAL:?}" \
  --title 'Piloto OCR' --page 1 --lang spa+eng \
  --json "${MARGINOCR_PILOTO:?}/mediciones/motor.json" \
  --diagnose "$MARGINOCR_PILOTO/mediciones/diagnostico"
```

Anota por foto tiempos de envío, aparición en la bandeja y fin del OCR.
Compara el resultado sin corregir con `referencia.tsv`. Cuenta, por tipo
de marca, las regiones acertadas, omitidas y detectadas de más. Registra
cuántas citas salieron exactas y cuántas necesitaron corrección. Distingue
una región omitida de una detectada con texto incorrecto. Anota falsos
positivos de la página sin marcas y si la sombra cambia el resultado.
El evaluador del corpus sintético no procesa correctamente el JSON 1.0
del motor actual y el recuento de este piloto se realiza de forma manual.

[Arranque con Android y GNOME](../README.md) · [Pruebas automatizadas](PRUEBAS.md)
