# REFERENCIAS — Investigación de repositorios

Fecha: 2026-11-18 (consulta vía API pública de GitHub). Verificado antes de reutilizar código.

| Repositorio | Licencia | Lenguaje | Veredicto |
|---|---|---|---|
| zirkelc/pyhighlight-ocr | **Sin licencia** | Python | Solo referencia conceptual. No copiar código. |
| zirkelc/highlights | **Sin licencia** | TypeScript | Solo referencia conceptual. No copiar código. |
| bwtymdb/scan2md | MIT | TypeScript | Reutilizable. Usa LLM de visión + Obsidian; nosotros somos 100 % local. |
| MinhasKamal/HighlightedTextDetector | MIT | Python | Reutilizable. Base técnica confirmada. |
| nikhaldi/booksnap | MIT | Kotlin | Reutilizable como referencia de pipeline móvil. |
| Woollim/obsidian-vision | MIT | TypeScript | Reutilizable como referencia de integración Obsidian. |

## Técnica confirmada (HighlightedTextDetector, MIT)

1. Igualización de histograma del canal Y (YCrCb).
2. Croma por píxel: `max(R,G,B) − min(R,G,B)` como medida de "color".
3. Umbral de Otsu sobre el croma → máscara de resaltado.
4. OCR con anotadores de texto y cuadros por palabra.
5. Asociación palabra ↔ máscara y reconstrucción de líneas.

Adaptación MarginOCR: usamos HSV multicolor (rangos por familia: amarillo,
naranja, verde, azul, violeta, rosa) + máscara relajada para "otros colores",
con operaciones morfológicas y componentes conectados. OCR local con
Tesseract (TSV con coordenadas), sin servicios externos.

## Decisiones de licencias

- Ningún código fue copiado de repos sin licencia (pyhighlight-ocr, highlights).
- El pipeline MarginOCR es implementación propia inspirada en la técnica MIT descrita.
- Tesseract (Apache-2.0), OpenCV (Apache-2.0), Pillow (MIT-CMU), NumPy (BSD):
  uso como dependencias externas, sin modificar.

## Pendiente de investigar (Grok / futuras iteraciones)

- Transformada de Hough para subrayados (tarea asignada a Grok).
- scan2md como referencia de formato de nota por libro y deduplicación.
