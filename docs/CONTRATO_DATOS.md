# Contrato de datos MarginOCR — `schema_version: 1.0`

Este documento fija el formato JSON que produce el motor y que cualquier
agente (Grok, Codex) o herramienta puede ampliar **sin reescribir el motor**.
Definición ejecutable: `src/marginocr/contract.py`.

## Reglas de compatibilidad

1. Los consumidores deben **ignorar claves desconocidas**. Añadir claves nuevas
   es compatible y no requiere subir versión.
2. Un cambio incompatible (renombrar o quitar claves, cambiar tipos) obliga a
   subir `schema_version` (1.1 si es aditivo con deprecación, 2.0 si rompe) y a
   registrarlo en `docs/DECISIONES.md`.
3. Las coordenadas son enteros `[x, y, w, h]` en píxeles de la **imagen de
   trabajo** (la escalada y corregida de inclinación, no el original). La
   transformación inversa está en `page.transform`.

## Estructura raíz

```json
{
  "schema_version": "1.0",
  "engine": "marginocr",
  "book": {
    "id": "ensayo-sobre-el-margen",
    "title": "Ensayo sobre el margen",
    "author": "",
    "language": "spa+eng"
  },
  "pages": [ /* PageResult... */ ]
}
```

## PageResult

```json
{
  "image_path": "/ruta/a/foto.jpg",
  "page_number": 7,
  "width": 900,
  "height": 1200,
  "words": [ /* Word... */ ],
  "regions": [ /* Region... */ ],
  "transform": {
    "original_width": 3000,
    "original_height": 4000,
    "working_width": 900,
    "working_height": 1200,
    "deskew_angle_deg": 1.8,
    "scale": 0.3
  }
}
```

## Word

| Campo | Tipo | Descripción |
|---|---|---|
| `id` | int | Identificador de palabra dentro de la página |
| `text` | str | Texto reconocido |
| `bbox` | [x, y, w, h] | Caja en imagen de trabajo |
| `conf` | float | Confianza OCR (0-100) |
| `line_id` | int? | Renglón asignado geométricamente |

## Region

| Campo | Tipo | Descripción |
|---|---|---|
| `id` | str | `h-001`, `u-001`, `u-ml-001`, `c-001`, `m-001`... |
| `kind` | enum | `highlight` \| `underline` \| `circle` \| `margin_mark` |
| `subtype` | str | Resaltado: color (`yellow`, `green`, `pink`, `orange`, `unknown`). Subrayado: `pencil` \| `pen` \| `mixed`. |
| `color` | str | Alias de `subtype` para el borrador Mistral `schema.py` (`marginocr/1`). Aditivo. |
| `bbox` | [x, y, w, h] | Caja en imagen de trabajo |
| `polygon` | [[x,y]...] | Contorno aproximado, coordenadas absolutas |
| `score` | float | Confianza del detector (0-1) |
| `word_ids` | [int] | Palabras asociadas, en orden de lectura |
| `text` | str | Fragmento reconstruido (orden de lectura) |
| `confirmed` | bool | Tiene palabras con texto; solo las confirmadas se exportan a Markdown |

## Cómo ampliar sin romper el motor (Grok)

- **Nuevo tipo de marca**: añadir `kind` nuevo (p. ej. `bracket`). Los
  consumidores existentes lo ignoran o lo muestran crudo. Registrar el valor
  en `PRIORITY` y `_words_for` de `associate.py` para que obtenga palabras.
- **Nuevos subtipos**: cadenas libres en `subtype`; nunca reutilizar un valor
  con otro significado.
- **Metadatos por página o por región**: claves nuevas en el dict; los
  dataclasses del motor las aceptan al leer si se añaden con valor por defecto.
- **Detectores nuevos**: devolver `list[contract.Region]`; conectar en
  `pipeline.process_page` y en `tests` con GT sintética.
- **Corrección manual**: la herramienta de revisión lee el JSON, cambia
  `confirmed`, `word_ids` o `text`, y el exportador Markdown no necesita cambios.

## Invariantes que el exportador asume

- `region.text` = palabras de `word_ids` ordenadas por (`line_id`, x).
- `word_ids` no tiene duplicados dentro de una región.
- Una palabra pertenece como máximo a una región de tipo `highlight`/`underline`
  (prioridad del motor); sí puede aparecer en un `circle`/`margin_mark`.
- `confirmed == false` ⇒ el exportador no la emite.
