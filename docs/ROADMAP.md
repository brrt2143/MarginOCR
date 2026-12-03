# MarginOCR — Roadmap

Convertir anotaciones de libros físicos en citas revisadas en local y
enlazarlas con el flujo CODE en Obsidian.

| Hito | Estado y evidencia |
| --- | --- |
| v0.0–v0.2 · Motor local | Motor existente. OpenCV + Tesseract, resaltados, subrayados, círculos y marcas de margen. |
| v0.3 · Precisión con libros físicos | Pendiente medir citas y regiones con fotos reales, además de conservar las pruebas sintéticas. |
| v0.4 · Bandeja y revisión | Implementado. Publicación atómica, deduplicación, cola recuperable, libro explícito y revisión web móvil. |
| v0.5 · Exportación CODE | Implementada en bóveda ficticia. Exportación explícita de citas aprobadas y nota enlazada para destilar. |
| v0.6 · Piloto Android → Linux | Arranque único con URL y QR, asignación explícita y revisión de lotes. El cliente oficial Linux transfirió a `lsq`. Queda por validar el teléfono y el icono de inicio. |
| v0.7 · Recepción sin GUI | `lsq` 0.1.0 integrado con PIN y publicación atómica, con recepción directa y cierre verificados en Linux. Lanzador GNOME preparado. |
| v0.8–v1.0 · Beta y publicación | Pendiente. Requiere prueba real, resultados de precisión, plan de mantenimiento y autorización del propietario. |

## Entregas públicas propuestas

Miércoles a las 10:00, hora de Ciudad Juárez (`America/Ciudad_Juarez`).
Cada rama acumula la anterior. Las primeras demostraciones explican código
existente en la versión base. La fecha representa publicación prevista.

| Fecha | Versión local | Material y condición |
| --- | --- | --- |
| 2026-12-09 | `v0.1.0` | Base funcional. Presentación y OCR selectivo en una página sintética. |
| 2026-12-16 | `v0.1.1` | Subrayados de lápiz y bolígrafo. Diagnóstico, límites y reproducción. |
| 2026-12-23 | `v0.1.2` | Evaluación reproducible bajo dos condiciones sintéticas, métricas y errores. |
| 2026-12-30 | `v0.1.3` | Receptor `lsq` e interoperabilidad probada en Linux. Android físico pendiente. |
| 2027-01-06 | `v0.1.4` | Taller de revisión web, cambio de libro y aprobación. |
| 2027-01-13 | `v0.1.5` | Exportación CODE y verificación con una bóveda ficticia. |
| 2027-01-20 | `v0.1.6` | Automatización local, preflight y perfil de tiempo y memoria. |
| 2027-01-27 | `v0.1.7rc1` | Candidata. La versión estable depende del piloto físico Android → Obsidian y sus criterios. |

La versión GitHub de cada semana debe estar disponible y verificada antes
de programar o publicar su texto de LinkedIn. Desplaza la fecha si la rama
enlazada o la evidencia no cumplen los criterios.

## Criterios del piloto

- Transferir una foto y un lote con la cámara de Android y LocalSend. Comprobar
  que una transferencia interrumpida no llega por el nombre definitivo.
- Cambiar el libro activo con una transferencia en curso. La foto conserva
  su destino explícito o queda pendiente de asignación.
- Completar OCR local en español e inglés, corregir citas y exportar
  únicamente regiones aprobadas a la bóveda ficticia.
- Mantener LocalSend como herramienta externa y reutilizar el motor v0.2.

[Arquitectura](ARQUITECTURA.md) · [Pruebas](PRUEBAS.md) · [Piloto con fotos reales](PRUEBAS_REALES.md) · [Integraciones](INTEGRACIONES.md)
