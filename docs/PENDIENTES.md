# PENDIENTES

## Piloto LocalSend y CODE

- [ ] Probar con Android el envío de una foto, un lote y una transferencia cancelada, en una Wi‑Fi privada y con la bóveda ficticia.
- [ ] Verificar con Android real descubrimiento, PIN, lotes, corte y el acceso directo de Chrome mediante el [protocolo de piloto](PRUEBAS_REALES.md).
- [ ] Confirmar qué sincroniza la bóveda de Obsidian. El complemento oficial Sync está habilitado en varias bóvedas. La vinculación remota de la bóveda objetivo requiere confirmar el estado que muestra Obsidian.
- [ ] Evaluar precisión del motor v0.2 con fotos reales y citas anotadas manualmente.


## Coordinación multiagente (prioritario)

- [ ] Confirmar con Codex el alcance de sus cambios del 28/11 22:41-22:56
      (marks.py, associate.py, synth.py, cli.py, eval.py) y acordar archivos
      de propiedad para evitar ediciones simultáneas.
- [ ] Eliminar módulos legados muertos tras esa coordinación:
      `schema.py`, `export.py`, `detect.py`, `colors.py`, `diagnostic.py`
      (importan símbolos inexistentes; nada activo los referencia).
      El contrato canónico es `contract.py` v1.0.

## Motor (asignado: Grok, con apoyo Mistral)

- [x] Hough para subrayados inclinados o discontinuos — hecho 2026-11-30
      (v0.2): HoughLinesP LOCAL por banda interlínea (±15°, minLineLength
      ≈ 0.4·ancho de palabra, maxLineGap 10), fusión colineal y control de
      soporte. Hough global y HoughCircles a página completa siguen
      descartados. Pendiente de re-ejecutar la suite (ver abajo).
- [ ] Re-ejecutar suite y eval-synth tras v0.2: la sesión del 30/11 no pudo
      (callback deniega `.venv/bin/*` y `/usr/bin/python3`). Comandos
      canónicos y puntos de riesgo en docs/PRUEBAS.md.
- [ ] Subrayados que arrancan a mitad de palabra y tachados.
- [ ] Círculos: validación con fotografías reales; hoy es experimental.
- [ ] Resaltadores de doble línea y subrayado-resaltado combinado.
- [ ] Umbrales HSV reales: afinar con fotos de los resaltadores del usuario.

## Validación (asignado: Hermes)

- [ ] Protocolo de evaluación con fotografías reales (GT manual, bóveda ficticia).
- [ ] Métricas CER/WER sobre OCR real (script de Hermes: qa/hermes/scripts/).
- [ ] Presupuesto de tiempo/RAM por página en i5-9500T.

## Producto

- [ ] Corrección manual de selecciones (v0.4): editar JSON y reexportar.
- [ ] Plugin Obsidian delgado que invoque el CLI (v0.5).
- [ ] Prueba física de cámara y LocalSend con Android. Ver [Integraciones](INTEGRACIONES.md).
- [ ] No adoptar scan2md como motor (fotos a LLM).

## Especialistas Agency Agents (../agency-agents-main, solo lectura)

Disponibles si se necesitan; no cargados en esta sesión:
`testing-evidence-collector`, `testing-reality-checker`,
`testing-test-automation-engineer`, `engineering-rapid-prototyper`.
No hay especialista específico de visión/OCR en el repositorio.
