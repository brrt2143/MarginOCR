# Traspaso de MarginOCR

Lee [README](../README.md), [Arquitectura](ARQUITECTURA.md),
[Integración con LocalSend](INTEGRACIONES.md), [Pruebas](PRUEBAS.md) y
[Roadmap](ROADMAP.md).

- El flujo diario comienza con `marginocr start --demo-vault`. Instala
  `lsq` 0.1.0 con `scripts/install-lsq`. El proceso anuncia **MarginOCR**
  en LocalSend, muestra la URL de revisión y conserva los códigos de
  arranque en el estado privado. La ruta alternativa con LocalSend de
  escritorio usa `watch`, `publish` y `serve`.
- En `src/marginocr/inbox.py`, la cola está en `inbox.sqlite3`, los
  originales en `originals/` y `worker.lock` limita a un worker por estado.
  `review.sqlite3` conserva ediciones y decisiones. Respeta el contrato
  [1.0](CONTRATO_DATOS.md) del motor.
- Usa la misma `--data-dir` y `--inbox-dir` en el flujo manual si
  personalizas rutas. Ambas deben estar fuera de Git, con un sistema
  de archivos local. Mantén la carpeta de recepción fuera de la bóveda.
  La raíz de la bandeja queda sin asignar. Cada subcarpeta tiene un ID fijo.
- El desarrollo y las pruebas de exportación usan una bóveda ficticia fuera
  del checkout. Exportar desde la web exige aprobación y página; la acción
  de destilar crea una nota que enlaza a las citas revisadas. Mantén los
  apuntes de usuario fuera de los delimitadores de MarginOCR.
- La recepción real con `lsq` y la transferencia con el cliente oficial
  de Linux están verificadas. El [piloto](PRUEBAS_REALES.md) deja preparada
  la comprobación con Android y las fotos de libros. La sincronización
  de la bóveda objetivo sigue sin confirmar.

## Verificación de una entrega

```bash
cd /ruta/a/MarginOCR
.venv/bin/python -m pip install -e '.[dev,web]'
tesseract --list-langs
.venv/bin/python -m pytest
.venv/bin/python -m pytest tests/test_launcher.py tests/test_review_web.py
```

Para validar en el teléfono, sigue el [piloto con una bóveda ficticia](../README.md#primera-prueba-desde-android).
Confirma un envío individual, un lote y una cancelación, y comprueba
si la app descubre el receptor elegido. Mantén la evaluación del OCR con
fotos reales separada de la comprobación del transporte.

[Decisiones](DECISIONES.md) · [Pendientes](PENDIENTES.md)
