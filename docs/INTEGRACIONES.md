# Integración con LocalSend

## Inventario local del 29 de noviembre de 2026

- EndeavourOS tiene `localsend-bin 1.17.0-1`. El receptor automático verificado `lsq 0.1.0` está disponible en `.venv/bin/lsq` mediante `scripts/install-lsq`.
- Syncthing `2.1.7-1` está inactivo y las rutas de sus carpetas no coinciden con las bóvedas registradas. Obsidian `1.15.1-1` tiene el complemento oficial Sync habilitado en cinco de doce bóvedas, incluida una de las dos marcadas abiertas en el registro. No aparecieron marcadores Git de bóvedas ni complementos comunitarios conocidos de sincronización. La asociación del complemento a una bóveda remota queda sin confirmar para la bóveda objetivo. La inspección se limitó a metadatos. **Ajustes → Sync → Bóveda remota** muestra si la bóveda abierta está conectada. [Configuración de Obsidian Sync](https://obsidian.md/help/sync/setup)
- La búsqueda inicial en `PATH` y `Codigo` no encontró otro receptor reutilizable. Durante la inspección, el puerto `53317` estaba libre. Para comprobarlo al iniciar un receptor, ejecutar `ss -ltn 'sport = :53317'` y `ss -lun 'sport = :53317'`.

## Recepción automática con lsq

`marginocr start --demo-vault` ejecuta `lsq` con alias **MarginOCR**, un
PIN privado y un límite de lote de 100 MiB. Recibe directamente en la
bandeja supervisada. En los lotes, publica al completar cada foto. Las fotos
completadas antes de una cancelación conservan su trabajo. `lsq` escribe
a `.part`, exige el tamaño declarado, comprueba SHA-256 cuando el emisor
lo incluye y sincroniza el archivo antes de renombrarlo. MarginOCR
comprueba la imagen y deduplica por SHA‑256 de contenido. Un corte abrupto
puede dejar un temporal, que la bandeja ignora.
[Guardado y cancelación en lsq](https://github.com/AlexDevFlow/lsq/blob/v0.1.0/src/receiver.rs#L447-L566)

`lsq` recibe TCP en todas las interfaces y usa UDP 53317 para multicast,
incluso con un puerto TCP alternativo. Usa una LAN privada, conserva el
PIN y ejecuta un solo receptor por carpeta. Si LocalSend para Linux ocupa TCP 53317, `start` selecciona 53318 y lo
muestra en la terminal. `--receiver-port` fija otro TCP. Si el teléfono
no descubre el receptor, revisa la misma Wi‑Fi y prueba la búsqueda de
dispositivos o la IP manual y el puerto mostrado en LocalSend. El botón **Encriptación** debe seguir activo.

En Linux se comprobó cliente oficial LocalSend 1.19.0 → `lsq` 0.1.0 por
HTTPS con dos PNG. El cliente oficial CLI no pide PIN, por lo que esa
prueba usó un receptor de prueba sin PIN. En otro ensayo, `lsq` sí
rechazó un PIN incorrecto, aceptó seis dígitos y no publicó el archivo
cancelado. El cliente de la app oficial implementa solicitud y reintento
con PIN; queda pendiente verificarlo en el teléfono.
[Cliente oficial y PIN](https://github.com/localsend/localsend/blob/v1.19.0/app/lib/provider/network/send_provider.dart#L246-L310)
· [Protocolo del piloto](PRUEBAS_REALES.md)

## Flujo con la aplicación oficial

1. Crear `~/.local/share/marginocr/localsend-staging/` y elegirla en LocalSend para Linux, en **Ajustes → Recibir → Guardar en carpeta**. Usar la red privada de confianza, mantener **Encriptación** activa y conservar la confirmación manual. Se puede activar **Requerir PIN**. Dejar desactivado **Guardado rápido**, incluido el de favoritos, y evitar **Compartir por enlace** en la versión instalada. [Textos y opciones de v1.17.0](https://github.com/localsend/localsend/blob/v1.17.0/app/assets/i18n/es-ES.json#L114-L141) · [Recepción con PIN](https://github.com/localsend/localsend/blob/v1.17.0/app/lib/provider/network/server/controller/receive_controller.dart#L185-L270)
2. Tomar las fotos con Android, seleccionarlas en la galería, compartirlas con LocalSend y aceptar el envío en Linux. Esperar a que LocalSend indique **Finalizado**. Publicar solo los archivos recibidos con éxito mediante `marginocr publish [--book-id ID] /ruta/foto1.jpg /ruta/foto2.jpg`. Si se omite `--book-id`, cada imagen queda sin asignar hasta la revisión. La aplicación instalada crea el nombre final antes de completar la transferencia. Si se interrumpe de forma abrupta, puede quedar un parcial con ese nombre. La carpeta de recepción permanece fuera de la bandeja supervisada. [Escritura y limpieza en v1.17.0](https://github.com/localsend/localsend/blob/v1.17.0/app/lib/util/native/file_saver.dart#L79-L158)
3. El worker procesa la bandeja `~/.local/share/marginocr/inbox/` y deja las regiones OCR en revisión. MarginOCR publica de forma atómica y conserva la copia original. Un receptor compatible con publicación atómica puede escribir directamente en esa bandeja o en `inbox/<book-id>/` si el lote pertenece explícitamente a ese libro. Las entradas de la raíz requieren asignación manual. La selección del libro activo por sí sola no reasigna los trabajos.
4. Revisar los resultados en la interfaz web y exportar de forma explícita. La subida desde el navegador es una alternativa optativa del mismo flujo. LocalSend transporta las fotos de entrada. La bóveda mantiene su sincronización habitual y el piloto utiliza una bóveda ficticia.

## Evaluación de receptores

Versiones y fechas de actividad verificadas el 29 de noviembre de 2026. Los tres proyectos de terceros permiten ejecutar el receptor en primer plano como usuario normal y configurar alias y destino. El código y las notas de cada versión son la referencia para las capacidades indicadas.

| Proyecto y mantenimiento | Recepción, seguridad y compatibilidad |
| --- | --- |
| **LocalSend oficial**, Apache-2.0. Instalado v1.17.0. Estable upstream v1.19.0, 24 nov 2026, con aplicaciones Linux y Android y artefactos CLI nativos. [Licencia](https://github.com/localsend/localsend/blob/v1.19.0/LICENSE) · [v1.19.0](https://github.com/localsend/localsend/releases/tag/v1.19.0) | La aplicación ofrece PIN, confirmación interactiva y destino configurable. La CLI v1.19.0 permite emparejar por certificado, alias y destino. El receptor de la CLI requiere TTY, utiliza una salida humana y no expone PIN. Su núcleo verifica tamaño y SHA-256 si se envía, pero abre el archivo con el nombre final. Mantener la carpeta intermedia con la app o CLI oficiales. [Opciones CLI](https://github.com/localsend/localsend/blob/v1.19.0/cli/src/main.rs#L33-L65) · [TTY y PIN](https://github.com/localsend/localsend/blob/v1.19.0/cli/src/app/mod.rs) · [Emparejamiento](https://github.com/localsend/localsend/blob/v1.19.0/cli/src/app/receive.rs#L146-L191) · [Escritura del núcleo](https://github.com/localsend/localsend/blob/v1.19.0/packages/core/src/http/server/common/save.rs#L105-L245) |
| **lsq**, Apache-2.0. v0.1.0, 6 jul 2026, con actividad en septiembre de 2026. [Licencia](https://github.com/AlexDevFlow/lsq/blob/v0.1.0/LICENSE) · [Release](https://github.com/AlexDevFlow/lsq/releases/tag/v0.1.0) · [Historial](https://github.com/AlexDevFlow/lsq/commits/main/) | Mejor candidato para un piloto desatendido. LocalSend v2.1 sobre HTTPS/IPv4, PIN compartido limitado por IP, recepción sin confirmación con `--yes` y límite opcional de tamaño del lote. Escribe a `.part` con nombre único, exige tamaño exacto, verifica SHA-256 si viene en el protocolo, sincroniza los datos y publica por renombre. Los eventos de recepción son texto. `--json` solo aplica a la lista de dispositivos. El autor probó con el escritorio oficial v1.17.0. Android y la coexistencia con la aplicación oficial quedan por verificar. [Compatibilidad](https://github.com/AlexDevFlow/lsq/blob/v0.1.0/README.md#L95-L129) · [CLI](https://github.com/AlexDevFlow/lsq/blob/v0.1.0/src/cli.rs#L20-L102) · [Finalización](https://github.com/AlexDevFlow/lsq/blob/v0.1.0/src/receiver.rs#L447-L555) |
| **zebroc/localsend-cli**, MIT. v0.1.2, 25 jul 2026, fecha de la última actividad publicada en el repositorio. [Licencia](https://github.com/zebroc/localsend-cli/blob/v0.1.2/LICENSE) · [Release](https://github.com/zebroc/localsend-cli/releases/tag/v0.1.2) · [Historial](https://github.com/zebroc/localsend-cli/commits/main/) | Receptor Go v2.1, `--daemon --alias --dstdir --pin`, HTTPS, PIN limitado por IP y registro textual. Recibe a `.part` y renombra tras verificar el tamaño exacto. El guardado de recepción carece de comprobación SHA-256 y sincronización a disco. El proyecto documenta que el descubrimiento por alias no está autenticado y que otro puerto también cambia el de descubrimiento multicast. Android no se comprobó localmente. [Seguridad y descubrimiento](https://github.com/zebroc/localsend-cli/blob/v0.1.2/README.md#L200-L243) · [Guardado](https://github.com/zebroc/localsend-cli/blob/v0.1.2/internal/server/receive.go#L30-L79) |
| **aduggleby/localsend-cli**, MIT. v0.9.2, 5 feb 2026, fecha de la última actividad publicada en el repositorio. [Licencia](https://github.com/aduggleby/localsend-cli/blob/v0.9.2/LICENSE) · [Release](https://github.com/aduggleby/localsend-cli/releases/tag/v0.9.2) · [Historial](https://github.com/aduggleby/localsend-cli/commits/main/) | Receptor Rust con PIN, autoaceptación, `--alias --json receive --output` y eventos estructurados. Descartado para publicar a la bandeja. Escribe al nombre final, carece de verificación de tamaño y hash y puede tratar un error del flujo como fin del cuerpo. Su cliente acepta certificados no válidos por compatibilidad. Android no se comprobó localmente. [Uso y TLS](https://github.com/aduggleby/localsend-cli/blob/v0.9.2/README.md#L100-L158) · [Guardado](https://github.com/aduggleby/localsend-cli/blob/v0.9.2/src/receive.rs#L183-L250) |

La aplicación instalada v1.17.0 corrige el aviso de escapada de directorio que afectaba hasta v1.16.1. Los avisos de suplantación en el descubrimiento UDP y de XSS en **Compartir por enlace** incluyen v1.17.0 en su rango y no indican una versión corregida. Para el piloto con fotos sintéticas, usar una red privada, comprobar el destinatario y aceptar cada envío. El alias por sí solo no acredita identidad. La revisión de los tres proyectos terceros no encontró avisos publicados en sus repositorios, lo que deja pendiente una auditoría propia antes de automatizar recepción permanente. [Aviso de directorio](https://github.com/localsend/localsend/security/advisories/GHSA-f7jp-p6j4-3522) · [Aviso de descubrimiento](https://github.com/localsend/localsend/security/advisories/GHSA-424h-5f6m-x63f) · [Aviso de enlace](https://github.com/localsend/localsend/security/advisories/GHSA-34v6-52hh-x4r4)

El repositorio del protocolo presenta la especificación v2.2, sin licencia explícita ni release propio. Se consultó como referencia y no se incorporó su código ni se reimplementó el protocolo. LocalSend usa por defecto `224.0.0.167:53317/UDP` para descubrimiento y `53317/TCP` para el servidor. El puerto TCP lo puede ocupar una sola aplicación en la misma dirección. Cerrar LocalSend oficial antes de iniciar otro receptor con los valores predeterminados. `lsq --port 53318` mantiene multicast en UDP 53317 para anunciar el TCP alternativo. Se comprobó que ambos receptores pueden escuchar a la vez en Linux con TCP 53317 y 53318. El descubrimiento desde Android queda pendiente. [Especificación de puertos](https://github.com/localsend/protocol#1-defaults) · [Servidor y descubrimiento de lsq](https://github.com/AlexDevFlow/lsq/blob/v0.1.0/src/cli.rs#L398-L532)

### Comprobación manual del receptor aislado

Para diagnosticar solo el receptor con el watcher aparte, el comando de evaluación es el siguiente. Ejecutarlo en una Wi‑Fi privada con la aplicación oficial cerrada. El PIN debe ser propio del piloto. El receptor acepta archivos de cualquier emisor que lo conozca.

```bash
read -rsp 'PIN de LocalSend: ' MARGINOCR_LOCALSEND_PIN
printf '\n'
lsq --alias MarginOCR receive --dest "$HOME/.local/share/marginocr/inbox" \
  --yes --pin "$MARGINOCR_LOCALSEND_PIN" --max-size 100M
unset MARGINOCR_LOCALSEND_PIN
```

La prueba local ejecutó el binario x86_64 en un espacio de red temporal con solo loopback. El SHA-256 del tarball coincidió con los metadatos de GitHub. El receptor HTTPS rechazó un PIN incorrecto sin publicar archivos. Con el PIN correcto recibió una PNG y luego un lote de dos PNG. `cmp` confirmó igualdad de las tres y no quedaron temporales `.part`. El binario temporal se descartó al concluir la prueba. Hermes devolvió HTTP 429 por el límite diario del nivel gratuito de OpenRouter, por lo que la investigación se completó con fuentes primarias y la validación se ejecutó localmente. [Artefacto y digest](https://api.github.com/repos/AlexDevFlow/lsq/releases/tags/v0.1.0)

## Dependencias de la interfaz web

El extra `web` se verificó con Flask 3.1.3 y Werkzeug 3.1.9 (BSD-3-Clause)
y Waitress 3.0.2 (ZPL-2.1). Los mantenedores publican correcciones de
seguridad y avisos. Las versiones probadas funcionan con Python 3.14 en
Linux y sus requisitos admiten Python 3.11. El watcher usa SQLite, sondeo
de la biblioteca estándar y Pillow, que el motor ya declara. LocalSend y
`lsq` son herramientas externas y se distribuyen de forma independiente.
[Flask y sus releases](https://github.com/pallets/flask/releases/tag/3.1.3) ·
[Werkzeug 3.1.9](https://pypi.org/project/Werkzeug/3.1.9/) ·
[Waitress 3.0.2](https://pypi.org/project/waitress/3.0.2/) ·
[Avisos de Waitress](https://github.com/Pylons/waitress/security/advisories)

## Otras referencias

El plugin propio de Obsidian queda como opción futura para invocar el exportador local. La revisión usa la interfaz web. BookSnap puede orientar una futura corrección de perspectiva. Obsidian Vision realiza OCR de página completa y scan2md usa un LLM remoto, así que se conservan como antecedentes del flujo. [BookSnap](https://github.com/nikhaldi/booksnap) · [Obsidian Vision](https://github.com/Woollim/obsidian-vision) · [scan2md](https://github.com/bwtymdb/scan2md)
