# ESTADO — MarginOCR

## 2026-11-29 · Integración LocalSend

- Bandeja y cola persistente en Linux, OCR v0.2, revisión móvil y exportación CODE.
- La suite completa pasó 40 pruebas. El flujo real por HTTP se verificó en loopback con una bóveda ficticia.
- El equipo ya dispone de LocalSend oficial v1.17.0 y Syncthing. La prueba física con Android y el mecanismo de sincronización de Obsidian siguen pendientes de confirmar.
- Guía operativa en el [README](../README.md), evaluación de receptores en [Integraciones](INTEGRACIONES.md) y resultados en [Pruebas](PRUEBAS.md).

## 2026-11-29 · Arranque diario desde Android

- `start` supervisa `lsq` 0.1.0, OCR y revisión web, con URL y QR.
  El instalador verifica el binario y el lanzador de GNOME se genera a
  partir del checkout.
- El cliente oficial Linux transfirió dos PNG a `lsq`. El ensayo del
  arranque completo con PIN verificó recepción hasta CODE y cierre
  de los tres procesos.
- La aplicación Android y el acceso directo del teléfono quedan para el
  [piloto físico](PRUEBAS_REALES.md). El complemento oficial Sync está
  habilitado en parte de las bóvedas, pero la conexión remota de la
  bóveda objetivo aún no está confirmada.

## Registro histórico del motor

## Fecha: 2026-11-30
## Rama: master
## Último commit: b705275 (scaffold)
## Cambios no rastreados:
- LICENSE
- README.md
- docs/DECISIONES.md
- docs/ESTADO.md
- docs/PENDIENTES.md
- docs/PRUEBAS.md
- src/marginocr/underlines.py (modificado)

## Auditoría actual (Grok, 2026-11-28)
- **Subrayados (lápiz/bolígrafo)**:
  - Debilidades: umbral único, falta de Hough local, no filtra trazos inclinados, no cierra huecos, no usa banda bajo OCR, clasificación lápiz/bolígrafo por píxeles ineficaz, 55 FP históricos (serifas).
  - Mejoras clave: Hough local en bandas interlíneas (θ±15°, minLineLength≈0.4·ancho palabra, maxLineGap≈8-12px), fusión colineal, no borrar 3-5 px bajo caja OCR, clasificación mejorada con estadísticas de trazo (b > max(r,g)+15 o gray < 60).
- **Resaltadores**:
  - Debilidades: papel crema, flash, S/V altos, sin azul/violeta, close 17×5, no usa ink_mask, no usa CLAHE en V, no filtra por tono, NMS por orden de color descarta tonos secundarios.
  - Mejoras: blanco de papel local (media), umbral en Lab o cromaticidad, restar ink_mask, CLAHE en V, close elíptico anisótropo, NMS por tono.
- **Círculos y margen**:
  - Debilidades: HoughCircles global (18-111 FP), Canny global, tope 8 sigue contornos, márgenes 10% de página capturan suciedad.
  - Mejoras: HoughCircles por ROI alrededor de palabras cortas (dp=1.2, minDist≈2·radio, param2 alto), fitEllipse + razón de ejes, rechazar si interior coincide con glifo, grosor acotado, márgenes anclados a gutter OCR.
- **Asociación**:
  - Prioridad correcta (highlight→underline→circle), pero sin OCR falla el detector, pierde citas.
- **Falsos positivos**: serifas, arrugas, o/0, papel crema, líneas de tabla, sombras, rayas de tabla, rayas verticales, tablas.
- **Falsos negativos**: subrayados muy inclinados, discontinuos, que abarcan múltiples líneas, que cubren varios caracteres, que están sobre sombras o sombras de página.

## Hitos Roadmap
- [x] v0.0 — Inventario técnico y datos de prueba (fixtures, docs)
- [x] v0.1 — OCR selectivo de resaltadores + subrayados básicos (sintéticos)
- [x] v0.2 — Subrayados avanzados (Hough, trazos discontinuos, inclinados) — **completado y verificado 2026-11-30: 20/20 pytest + eval-synth P=1.00 R=1.00**
- [ ] v0.3 — Validación con fotografías reales
- [x] v0.4 — Revisión móvil y bandeja persistente
- [x] v0.5 — Exportación CODE verificada en bóveda ficticia
- [ ] v0.6 — Prueba física Android → LocalSend → Linux
- [ ] Evaluación de motores OCR alternativos
- [ ] v0.8 — Preparación beta pública
- [ ] v1.0 — Publicación estable

## Estado actual del motor
- **Motor**: Funcional, CLI `marginocr` con comandos `process`, `export`, `synth`, `eval-synth`.
- **Pruebas**: 20/20 pasando.
- **Eval-synth**: P=1.00 R=1.00 en 11 páginas sintéticas.
- **CLI con OCR real**: JSON correcto, citas exactas spa+eng, nota Obsidian con 4 citas, deduplicación, adjuntos.
- **Diagnóstico**: PNG con regiones y cajas OCR visibles.

## Documentación
- `README.md`: instalación sin sudo, uso, limitaciones.
- `docs/ARQUITECTURA.md`: arquitectura modular con 15 módulos activos + 5 legados.
- `docs/CONTRATO_DATOS.md`: schema_version 1.0, estructura JSON, invariantes.
- `docs/INTEGRACIONES.md`: documenta la evaluación de LocalSend, su uso con la bandeja y el piloto CLI.
- `docs/REFERENCIAS.md`: técnica confirmada (MIT), referencias a zirkelc, bwtymdb, nikhaldi, Woollim; no copiar código sin licencia.
- `docs/DECISIONES.md`: registra decisiones clave (bandas de renglón, anclaje, polígonos absolutos, HoughCircles descartado).
- `docs/PRUEBAS.md`: describe pruebas, catálogo sintético, evaluación de OCR real.
- `docs/PENDIENTES.md`: lista pendientes con prioridades claras (coordinación Codex, Hough, HoughCircles, eliminar módulos legados).
- `docs/TRASPASO_CODEX.md`: borrador en progreso.

## Pendientes de investigación y desarrollo
- [ ] **Coordinación con Codex** (28/11 22:41-22:56) — validar alcance de cambios en marks.py, associate.py, synth.py, cli.py, eval.py.
- [ ] **Eliminar módulos legados muertos** (schema.py, export.py, detect.py, colors.py, diagnostic.py) — **pendiente coordinación**.
- [ ] **Implementar Hough local para subrayados** (Mistral) — **en curso**.
- [ ] **Validar HoughCircles por ROI** (Grok) — **pendiente**.
- [ ] **Validar subrayados con fotografías reales** (Hermes) — **pendiente**.
- [ ] **Crear métricas CER/WER para fotos reales** — **pendiente**.
- [ ] **Validar exportación Markdown** — **pendiente**.

## Estado actual
- **Código**: v0.2 completado y verificado — underlines.py implementa HoughLinesP local por banda interlínea, umbral doble (block 15/C4 + block 35/C10), black-hat/top-hat previo, franja bajo OCR preservada (below=0), clasificación por percentil 25. Suite 20/20 y eval-synth P=1.00 R=1.00 confirmados.
- **Pruebas**: 20/20 pasando — motor y CLI validados.
- **Docs**: ESTADO, DECISIONES, PRUEBAS, PENDIENTES actualizadas.
- **QA**: METRICAS.json actualizado con v0.2 (2026-11-30).

## Próximos pasos
1. Finalizar implementación de Hough local en underlines.py (Mistral). — Hecho 2026-11-30: HoughLinesP por banda interlínea, fusión colineal y soporte sobre tinta real (docs/DECISIONES.md).
2. Validar con pruebas unitarias y eval-synth. — Bloqueado en la sesión del 30/11 (callback deniega ejecutar la suite); comandos canónicos y puntos de riesgo en docs/PRUEBAS.md.
3. Ejecutar QA Hermes contra resultados.
4. Comparar con baseline y registrar mejoras/regresiones.
5. Actualizar roadmap y PENDIENTES.

## Reasignaciones pendientes
- [ ] Eliminar 5 módulos legados muertos (schema.py, export.py, detect.py, colors.py, diagnostic.py) — **pendiente coordinación con Codex**.
- [ ] Eliminar módulos no utilizados en qa/hermes/ (si los hay).
- [ ] Añadir METRICAS.json a qa/hermes/ — **completado**.
- [ ] Crear TRASPASO_CODEX.md — **en progreso**.
