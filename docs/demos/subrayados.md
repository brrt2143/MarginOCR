# Diagnóstico de subrayados

Abre los originales sintéticos y sus diagnósticos lado a lado. La Hough
local busca trazos en bandas entre líneas y comprueba su relación con el
texto reconocido. Revisa a qué frase atribuye cada línea, los cortes y las
marcas que podría añadir en zonas de margen.

```bash
demo=$(mktemp -d -t marginocr-subrayados.XXXXXX)
.venv/bin/marginocr process fixtures/synth/underline_pen_straight.png \
  fixtures/synth/underline_pencil.png --title "Subrayados" --lang spa+eng \
  --json "$demo/subrayados.json" --diagnose "$demo/diagnosticos"
.venv/bin/python -m pytest tests/test_underlines.py tests/test_false_positives.py
```

El procedimiento usa el motor de la primera entrega. Los trazos reales,
la curvatura del papel y el grafito tenue requieren un piloto separado.
