# DECISIONES

## 2026-11-28 — Supresión de texto por bandas de renglón (underlines.py)

Diagnóstico con máscaras: las serifas de la línea base forman componentes
horizontales dentro de las cajas OCR pero por debajo del "núcleo" del 72 % que
se enmascaraba, y la tinta de los glifos rebasa ~2 px la caja declarada,
conectándose entre palabras. Decisión: borrar bandas completas por renglón
(minX→maxX, borde superior→inferior + 2 px) en vez de cajas por palabra.
Elimina los 55 falsos positivos del detector de subrayados.

## 2026-11-28 — Anclaje a texto obligatorio para subrayados

Todo subrayado candidato debe tener palabras encima con solape en X ≥ 0.25 y
hueco ≤ max(14 px, 0.9·alto de palabra). Descarta trazos en zonas vacías:
arrugas (9 FP), sombras y arcos de círculos (1 FP).

## 2026-11-28 — Clasificación lápiz/bolígrafo por píxeles del trazo

Antes se promediaba la ROI completa (incluido papel), lo que daba clases
incorrectas. Ahora se muestrean solo los píxeles del componente: azul
dominante (b > max(r,g)+15) o muy oscuro (media < 60) → bolígrafo; resto → lápiz.

## 2026-11-28 — Polígonos en coordenadas absolutas

Los polígonos de subrayado eran relativos a su caja. Ahora son coordenadas
absolutas de imagen, igual que los de resaltados. El contrato lo documenta.

## 2026-11-28 — HoughCircles sustituido por circularidad de contornos

(cambio introducido por el agente concurrente; se mantiene). HoughCircles
sobre la página completa producía 18-111 círculos fantasma por página.
Ahora: contornos con circularidad ≥ 0.62, radio acotado, 1-2 palabras dentro.

## 2026-11-28 — contract.py es el formato canónico

Existen módulos legados (`schema.py`, `export.py`, `detect.py`, `colors.py`,
`diagnostic.py`) con un borrador de contrato `marginocr/1` y símbolos rotos
(importan `OcrWord`, que no existe). No los elimino en esta sesión porque
otro agente los editó hace minutos; quedan pendientes de eliminación
coordinada (ver PENDIENTES). El contrato válido es `contract.py` v1.0 y su
doc es docs/CONTRATO_DATOS.md.

## 2026-11-28 — Técnicas clásicas: cuáles se quedaron

Evaluadas sobre el catálogo sintético (no fotos reales):

- Umbral adaptativo + iluminación normalizada: útil.
- Morfología horizontal y componentes conectados: útiles.
- Asociación espacial con cajas OCR: imprescindible para confirmar citas.
- Hough de escritorio (`deskew.py`): útil para inclinación.
- HoughLinesP global para subrayados: descartado (pies de letra, tablas).
- HoughCircles a página completa: descartado (18–111 FP).

## 2026-11-28 — Propuesta anterior de captura Android

No integrar scan2md como motor (envía fotos a LLM). Preferir CLI Python +
web local en LAN para v0.6, y un plugin Obsidian delgado en v0.5.
Detalle: `docs/INTEGRACIONES.md`.

## 2026-11-28 — Puntuación orientada a GT se mantiene

`eval.py` permanece como está: cada región GT cuenta como detectada si alguna
predicción coincide (centro Y ±10 y solape X ≥ 0.4 en subrayados). Con el
detector nuevo no hace falta relajar el emparejamiento: las regiones
multilínea se detectan por renglón y emparejan una a una.

## 2026-11-30 — v0.2: umbral adaptativo a dos escalas + realce hat previo

`_stroke_binary` fusiona tres fuentes: adaptativo gaussiano block 15 / C 4
(grafito débil), block 35 / C 10 (bolígrafo) y black-hat/top-hat horizontal
(elemento (ancho/40 | 1, 5), umbral fijo 45) calculado ANTES del umbral sobre
la iluminación normalizada. El black-hat responde con fuerza uniforme a
trazos oscuros más finos que el elemento aunque la iluminación varíe, y
cancela sombras amplias (mayores que el elemento ⇒ cierre ≈ imagen ⇒
respuesta 0). El top-hat cubre tinta más clara que el papel.

## 2026-11-30 — HoughLinesP LOCAL por banda interlínea, no global

La Hough global seguía descartada; v0.2 la introduce acotada: una llamada
por banda interlínea (desde 1 px bajo el fondo de tinta de un renglón hasta
2 px antes del techo del siguiente, ±24 px en X, altura acotada), ángulos
±15°, minLineLength ≈ 0.4·ancho medio de palabra del renglón, maxLineGap
10 px. Los segmentos colineales (±6°, desfase vertical ≤ 4 px) se fusionan
para trazos discontinuos y solo se pintan (grosor 2) si ≥ 30 % de sus puntos
caen sobre tinta real (±1 px), para no inventar puentes. El hueco máximo de
fusión, max(20, min_len/2) px, evita unir dos frases subrayadas aparte en la
misma fila.

## 2026-11-30 — La franja de 3-5 px bajo la caja OCR se busca, no se borra

`_line_band_mask` pasa de below=2 a below=0: el borrado de texto termina en
el borde inferior de la caja y la banda interlínea empieza 1 px más abajo.
Un subrayado pegado al renglón deja de perderse. Los trazos de 1 px quedan
excluidos en `_from_components` (h ≥ 2); los muy finos dependen del repinte
de la Hough. La ganancia real se validará con fotografías (v0.3).

## 2026-11-30 — Clasificación lápiz/bolígrafo por percentil y cromía

La media de gris cedía ante bordes anti-aliased de trazos finos. Ahora:
bolígrafo si azul dominante (b - max(r,g) ≥ 12 y b ≥ 45, presencia azul
absoluta) o si el percentil 25 del gris del trazo < 50 con cromía ≤ 35;
resto, lápiz. El p25 refleja el núcleo del trazo aunque los bordes claros
suban la media. Fuera de alcance, igual que antes: tintas rojas o sepia se
clasifican como lápiz.

## 2026-11-29 — LocalSend como transporte externo

La cámara de Android y LocalSend cubren la captura y el envío. LocalSend
oficial deja los archivos en una carpeta separada. `publish` incorpora
las fotos que el emisor declara finalizadas mediante publicación atómica.
El receptor automatizado queda como piloto opcional. El protocolo y el
motor permanecen desacoplados.

La raíz de `inbox/` requiere una asignación explícita. Una carpeta de libro,
`publish --book-id` o el formulario de subida fijan el destino antes del
OCR. La cola conserva el primer trabajo por SHA-256. El libro activo cambia
la selección en pantalla.

La revisión humana guarda aprobación explícita por región, página, texto y
comentario. La exportación CODE escribe únicamente Markdown cuando el
usuario solicita la acción. El traslado a destilación es un enlace a las
citas, que permite corregirlas sin duplicar el contenido.

[Arquitectura](ARQUITECTURA.md) · [Evaluación de receptores](INTEGRACIONES.md)

## 2026-11-29 — Recepción automática y arranque único

`start` usa el binario externo verificado `lsq` 0.1.0 y supervisa los tres
procesos en primer plano. En el flujo ordinario cada imagen completa entra
por renombre al directorio supervisado, que preserva el enrutado explícito
y la deduplicación del motor. El PIN y el código web se guardan en el
estado privado para reutilizarlos. La URL detectada y el QR se muestran
en la terminal. El acceso directo de Chrome almacena esa URL.

El libro activo se elige en el selector y cada foto de LocalSend se
asigna explícitamente al revisar. El botón de asignación lleva el ID
del libro mostrado para que un cambio en otra sesión no la reasigne.
La exportación CODE permanece manual y las pruebas escriben a la bóveda
ficticia. [Arquitectura](ARQUITECTURA.md) · [Pruebas físicas](PRUEBAS_REALES.md)
