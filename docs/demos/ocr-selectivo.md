# Demostración de OCR selectivo

Instala MarginOCR y Tesseract con español e inglés como indica el [README](../../README.md).
La muestra `fixtures/synth/highlight_yellow.png` fue generada por el
catálogo del proyecto y contiene texto de prueba.

```bash
demo=$(mktemp -d -t marginocr-demo.XXXXXX)
.venv/bin/marginocr process fixtures/synth/highlight_yellow.png \
  --title "Demostración" --page 7 --lang spa+eng --json "$demo/ocr.json" \
  --diagnose "$demo/imagenes"
.venv/bin/python - "$demo/ocr.json" <<'EOF'
import json
import sys
from pathlib import Path
page = json.loads(Path(sys.argv[1]).read_text())["pages"][0]
for region in page["regions"]:
    if region["confirmed"]:
        print(region["kind"], region["text"])
EOF
```

Compara las marcas visibles con las citas y el diagnóstico. El atributo
`confirmed` en el motor indica asociación con palabras. La aprobación
humana se guarda aparte en la interfaz web.
