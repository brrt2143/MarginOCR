# MarginOCR · Biblioteca 0.4.0-beta.1

MarginOCR convierte marcas en fotos de libros en citas revisables. En **Notas** puedes buscar por título, autor, edición, ISBN, etiqueta, página o texto aprobado. Cada cita enlaza con su foto original. **Editar ficha** permite distinguir ediciones de un mismo título y actualizar sus datos. **Opciones de Markdown** permite omitir números de página y comentarios antes de guardar.

En Android puedes importar o tomar fotos, subrayar un pasaje sobre la imagen y guardar las citas aprobadas de un libro en un solo archivo Markdown. Se comprobó la actualización desde beta.5 con una biblioteca de muestra en un emulador Android 15 de 4 KiB. La APK conserva dependencias nativas con alineación de 4 KiB y la ejecución en dispositivos de 16 KiB sigue pendiente.

El catálogo de lanzamientos está en la [rama principal de MarginOCR](https://github.com/brrt2143/MarginOCR/tree/main).

## Python

Instala Python 3.11 o posterior y Tesseract con los idiomas `spa` y `eng`. Desde la raíz del repositorio, crea el entorno y abre la biblioteca.

```sh
python3 -m venv .venv
. .venv/bin/activate
python -m pip install -e '.[dev,web]'
marginocr serve --allow-upload
```

En la biblioteca puedes crear un libro y cargar una imagen de muestra desde el navegador. [Abrir la biblioteca local](http://127.0.0.1:8765/)

## Android

Usa JDK 21, Gradle 8.12, Python 3.10 para Chaquopy, Android SDK Platform 35 y Build Tools 35.0.0. Configura `ANDROID_HOME` con la ruta de tu SDK. La primera compilación descarga las dependencias y verifica los modelos de Tesseract.

```sh
gradle -p android :app:assembleDebug
adb shell getconf PAGE_SIZE
adb install -r android/app/build/outputs/apk/debug/app-debug.apk
```

Prueba primero en un emulador de prueba que devuelva `4096`. Para actualizar una instalación existente, compila con su misma firma.

Para diagnosticar la alineación en 16 KiB:

```sh
python android/verificar-apk-16k.py android/app/build/outputs/apk/debug/app-debug.apk
```

Esta candidata registra incompatibilidades de alineación. La prueba de arranque y OCR requiere un dispositivo o emulador que devuelva `16384` con `adb shell getconf PAGE_SIZE`.

## Pruebas

```sh
python -m pytest
marginocr synth --out muestras
```

La suite usa dos imágenes sintéticas para probar la importación y revisión. El segundo comando genera imágenes sintéticas adicionales para explorar los detectores.
