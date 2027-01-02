# Revisión técnica de ESP-IDF-Mobile y Motor-IDF

**Fecha:** 2027-01-02  
**Alcance:** lectura estática de `SHARKxXx369/ESP-IDF-Mobile` (`main`, commit [`091f262e`](https://github.com/SHARKxXx369/ESP-IDF-Mobile/commit/091f262e396500e8fbd89450a58788df94264600), versión 7.8.0) y `SHARKxXx369/Motor-IDF` (`main`, commit [`cf2f77d1`](https://github.com/SHARKxXx369/Motor-IDF/commit/cf2f77d1a26b3babd20e90de185335504b0bd0c9)). No se ejecutaron los workflows ni pruebas en hardware. Las referencias de líneas corresponden a esos commits.

## Hallazgos confirmados

### H1. Código de proyecto importado puede leer el token local y datos de la app

- **Gravedad:** Alta. **Confianza:** 9/10.
- **Ubicación:** `Motor-IDF/imagen/idf_build_server.py:462–503, 569–594, 683–690`; `ESP-IDF-Mobile/app/src/main/java/com/example/engine/EngineService.kt:65–69`.
- **Evidencia:** el servidor entrega los archivos del proyecto a CMake/Ninja. La configuración invoca `idf.py reconfigure` y la compilación ejecuta Ninja como el mismo usuario/entorno que mantiene el servidor. El token vive en `~/.idf-mobile/token` (en el entorno proot, `/root/.idf-mobile/token`). No se observa aislamiento del proceso de compilación respecto a ese archivo ni a otros proyectos.
- **Reproducción:** 1) Preparar un ZIP ESP-IDF con un `CMakeLists.txt` que ejecute un comando durante la configuración. 2) Importarlo y compilarlo. 3) El comando puede leer `/root/.idf-mobile/token` y exfiltrarlo por red. El token permite usar las rutas autenticadas del servidor. Requiere que el usuario compile el proyecto hostil; no es un bypass de red sin interacción.
- **Corrección mínima:** ejecutar build/configuración en un entorno realmente aislado del UID y de los archivos privados de la app; no montar el token, otros proyectos ni datos privados dentro del entorno compilador. `proot` por sí solo no constituye ese aislamiento.
- **Nota:** `Motor-IDF/README.md:45–46` advierte que no se compilen ZIP no confiables, pero la advertencia no evita el acceso si el usuario los compila.

### H2. Job de APK ejecuta Gradle teniendo disponible el secreto de firma y permiso de publicación

- **Gravedad:** Media. **Confianza:** 8/10.
- **Ubicación:** `Motor-IDF/.github/workflows/apk.yml:10–11, 19, 37–48`.
- **Evidencia:** el job posee `contents: write`; checkout no deshabilita la persistencia de credenciales. El flujo decodifica `FIRMA_BASE64` a un archivo del runner y exporta su ruta mediante `GITHUB_ENV`; luego ejecuta Gradle. Código de build o plugin malicioso podría leer keystore y credenciales de checkout durante ese job.
- **Reproducción:** si una dependencia/plugin o el build script ejecutado por Gradle está comprometido en una ejecución del workflow, el proceso puede leer el keystore y las credenciales disponibles para el job.
- **Corrección mínima:** build en un job separado con `contents: read`, `persist-credentials: false` y sin secretos. Un job de firma/publicación separado debe recibir solo el artefacto; no debe ejecutar código del repo ni Gradle.
- **Alcance:** no se observó evidencia de una filtración ya ocurrida. La explotación requiere código malicioso o una dependencia comprometida.

### H3. Configuración de firma del workflow no coincide con la variante Gradle construida

- **Gravedad:** Media. **Confianza:** 9/10.
- **Ubicación:** `Motor-IDF/.github/workflows/apk.yml:37–48`; `ESP-IDF-Mobile/app/build.gradle.kts:27–40, 43–56`.
- **Evidencia:** el flujo prepara `firma.p12` y configura `FIRMA_ARCHIVO`, pero construye `assembleDebug`. La variante debug espera `${rootDir}/debug.keystore`; el flujo no genera ese archivo en el checkout limpio. La variante release, a su vez, consume otras variables (`KEYSTORE_PATH`, `STORE_PASSWORD`, `KEY_PASSWORD`) y el alias `upload`, distintos a las variables/ruta/alias `idf` que prepara el flujo.
- **Reproducción:** ejecutar `apk.yml` en checkout limpio y verificar con `apksigner verify --print-certs` el APK resultante; la ruta de `debug.keystore` configurada no se crea en ese job.
- **Corrección mínima:** alinear variante, ruta, alias y variables de firma; verificar el certificado del APK publicado y fallar si no coincide con el certificado esperado.

### H4. `packInstalled()` no invalida un paquete cuando cambia su contenido

- **Gravedad:** Media. **Confianza:** 10/10.
- **Ubicación:** `ESP-IDF-Mobile/app/src/main/java/com/example/engine/Engine.kt:164–179`.
- **Evidencia:** la comprobación de instalado se basa en la existencia del marcador, aunque este guarda el SHA instalado. Si se publica una nueva versión para el mismo ID estable (`xtensa`, `riscv`), el marcador anterior puede hacer que se omita la actualización.
- **Reproducción:** instalar paquete, cambiar el paquete servido manteniendo el mismo ID, actualizar la app e iniciar instalación; la marca antigua satisface la comprobación y evita descargar el nuevo contenido.
- **Corrección mínima:** comparar el hash/targets del marcador con el manifiesto vigente y reinstalar si difieren.

### H5. Fuentes correspondientes de Debian/GCC no quedan evidenciadas junto a la distribución del rootfs

- **Gravedad:** Media. **Confianza:** 8/10. Requiere revisión de los paquetes exactos y su distribución para una conclusión legal definitiva.
- **Ubicación:** `Motor-IDF/README.md:48–56`; `Motor-IDF/scripts/fuentes.py:31–74`; `Motor-IDF/imagen/Dockerfile:1–14`.
- **Evidencia:** el paquete de fuentes generado en el repo cubre proot, libtalloc y libandroid-shmem. El `rootfs.tar.gz` también distribuye Debian y herramientas, incluido GCC. El README ofrece referencias generales a `snapshot.debian.org` y crosstool-NG, pero el flujo no evidencia una oferta versionada de fuentes correspondientes ni las fuentes exactas con parches del GCC/binarios incluidos.
- **Reproducción/verificación:** descargar el rootfs de la release, inventariar paquetes GPL/LGPL incluidos y contrastar sus versiones, parches y avisos con las fuentes/avisos ofrecidos en esa misma distribución.
- **Corrección mínima:** publicar fuentes correspondientes y parches exactos para los componentes afectados, o la oferta de fuentes válida que aplique; incluir textos de licencia/avisos requeridos. No es un dictamen legal.

## Carreras y recuperación de instalación

### H6. Recarga de paquetes puede solaparse con el inicio de compilación

- **Gravedad:** Baja (riesgo condicional). **Confianza:** 6/10 sobre impacto; ventana confirmada en código.
- **Ubicación:** `Motor-IDF/imagen/idf_build_server.py:285–319, 391–404`.
- **Evidencia:** `register_packs()` escribe a archivo temporal y luego reemplaza con `tmp.replace(path)`, evitando truncar el JSON en el flujo normal. Sin embargo, `refresh_packs()` comprueba `self.current` sin sincronización y el worker asigna ese valor después; una recarga en esa ventana puede coincidir con el comienzo de una compilación y reasignar `self.env`/`self.targets`.
- **Reproducción:** forzar temporalmente una pausa entre la comprobación de `self.current` en `refresh_packs()` y la asignación del worker; solicitar una compilación y una recarga de tools simultáneamente.
- **Corrección mínima:** usar un mismo lock para transición de estado de build y refresh; rechazar o encolar refresh mientras el build está activo.
- **Límite de evidencia:** no se confirmó corrupción de `idf-env.json` ni un fallo de build reproducible. No se halló otro escritor concurrente dentro de los repositorios revisados.

### Instalación de paquetes: comportamiento confirmado y límites

- **Red interrumpida:** el archivo parcial se conserva y el retry usa `Range`; SHA-256 se verifica antes de extraer y el parcial se elimina si el hash no coincide (`Engine.kt:183–204, 215–243`). No se observó que un archivo incompleto se marque como instalado.
- **Almacenamiento agotado:** se comprueba espacio estimado antes de descargar, pero no se reserva. Si se agota durante descarga/extracción, el proceso falla. El marcador se escribe al terminar la extracción, así que una extracción interrumpida no debería aparecer instalada (`Engine.kt:168–180`).
- **Apagado durante descarga/verificación:** `stopping` se revisa en los puntos de cancelación correspondientes. Una vez iniciado `tar`, no se consulta durante la extracción; la extracción puede continuar si se solicita apagar en ese momento (`Engine.kt:193–204`; `EngineService.kt:170–190`). No se observó un marcador de éxito escrito antes del final.
- **Muerte de la app:** el archivo descargado permanece en almacenamiento privado y el marcador se crea después de `tar`. El comportamiento del hijo ante muerte abrupta del proceso no está garantizado por el código revisado; el siguiente inicio no debería considerar instalado un pack sin marcador.
- **Concurrencia:** `installingPack.compareAndSet(null, id)` serializa las solicitudes de packs del servicio (`EngineService.kt:98–105`). El WakeLock de pack tiene límite de una hora y no se renueva; el WakeLock de compilación sí se renueva mientras detecta build activo (`EngineService.kt:25–30, 103–105, 138–155`). La instalación inicial del rootfs no adquiere ese WakeLock.
- **Manifiestos:** `chips.properties` y `rootfs.properties` son assets generados por CI e ignorados por el repo (`.gitignore:21–23`); sus URL, tamaños y hashes concretos no se pudieron verificar desde `main`.

## ROM, QEMU y cobertura de chips

### Protocolo de estado ROM

**No se confirmó defecto** en leer los cuatro bytes del sufijo para ESP32, S2, S3, C3, C6 y H2. `EspRomProtocol.kt:151–153, 492–498` lee los dos primeros de ese sufijo como status/error. Esto coincide con el manejo de esptool para ROM (excepto ESP8266), que trata esos dos como status y dos como reservados ([esptool `loader.py`](https://github.com/espressif/esptool/blob/master/esptool/loader.py#L669-L697)). Esta comparación confirma formato/posición en protocolo, no prueba funcionalidad física para los seis chips. La respuesta de `GET_SECURITY_INFO` de S2/C6/H2 no queda validada por las pruebas QEMU descritas.

### QEMU y workflow `chips.yml`

- **Gravedad:** Media para el falso verde de CI; confianza 8/10.
- El workflow compila seis targets, pero su matriz QEMU solo flashea ESP32, S3 y C3 (`chips.yml:41, 73–77`). Además, el checkout de ESP-IDF-Mobile usa `RAMA`, predeterminada a `unificada`, no `main` (`chips.yml:10–14, 20–21, 79–80`); una ejecución normal no valida el `main` 7.8.0 solicitado.
- `QemuFlashTest.kt:26–38` tiene `enterBootloader()` y `setBaudRate()` como no-ops, por lo que no prueba bootloader real ni USB Android. El ID de flash se imprime pero no se comprueba (`64–66`). No detecta desconexión USB, permisos USB, UART/USB-serial, ruido/errores de transporte, fallos eléctricos, alimentación, straps/pines de boot, timing real ni recuperación ante interrupción de escritura.
- **Falso positivo posible:** `chips.yml:113–118` ignora el exit code de QEMU (`timeout … || true`) y solo falla con ausencia de marcadores específicos o dos mensajes de error. Si el firmware emite ambos marcadores y luego termina con otro fallo/reset/watchdog no reconocido, la prueba puede quedar verde.
- **Corrección mínima:** fijar checkout en `main` para esa validación; comprobar exit code y estado final de QEMU sin ocultar fallos; añadir targets/modelos QEMU disponibles y complementar con pruebas USB/bootloader físicas antes de declarar los seis chips probados.

## Seguridad de HTTP y extracción

- El servidor liga a `127.0.0.1`, valida Host/Origin y autentica las rutas protegidas con token (`idf_build_server.py:659–690`). El token se genera con entropía criptográfica y modo `0600` (`569–594`). **No se confirmó bypass del token** en el código observado.
- La extracción ZIP valida rutas antes de escribirlas (`idf_build_server.py:60–80`); no se confirmó path traversal ZIP directo.
- Rootfs/paquetes tar se verifican por SHA antes de extraer (`Engine.kt:183–204`), con hashes empaquetados como assets del APK. No se confirmó extracción de tar controlada por atacante independiente del APK/manifiesto.
- El riesgo de proyectos maliciosos descrito en H1 permanece: es ejecución de build autorizada por la aplicación, no traversal del ZIP.

## Tres prioridades antes de probadores externos

1. Aislar la ejecución de proyectos: un ZIP hostil compilado puede acceder al token local y a datos privados.
2. Separar completamente build y firma/publicación y alinear la configuración Gradle con el certificado esperado.
3. Corregir comparación del SHA en los marcadores de packs y reducir falsos verdes/cobertura incompleta en CI antes de afirmar compatibilidad multi-chip.

## Alcance de validación

Auditoría estática remota de los commits indicados. No se cambiaron los repositorios auditados ni se ejecutaron builds, workflows o pruebas físicas como parte de la auditoría.