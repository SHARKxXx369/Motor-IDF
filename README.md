# Motor IDF

Entorno para compilar y flashear proyectos ESP-IDF desde Android, sin computadora y sin Termux.
Acompaña a [ESP-IDF Mobile](https://github.com/SHARKxXx369/ESP-IDF-Mobile), el editor y flasheador.

## Contenido

- [Descargas](#descargas)
- [Uso con dos apps](#uso-dos-apps)
- [Compatibilidad probada](#probado)
- [Arquitectura](#cómo-está-hecho)
- [Seguridad](#seguridad)
- [Software de terceros](#software-de-terceros)

## Descargas

### Una sola app (recomendada)

[esp-idf-mobile.apk](https://github.com/SHARKxXx369/Motor-IDF/releases/download/fase1/esp-idf-mobile.apk)
trae el editor y el motor juntos, sin código de emparejamiento (rama `unificada` de ESP-IDF-Mobile,
publicada por `unica.yml`). Toca la barra «Build server off» → **Instalar y encender**. Apaga antes
IDF Motor: ambos usan el puerto 8765. Probada en un Galaxy S25 Ultra con un
ESP32-S3 por CP2102: instalación, compilación, flasheo y Monitor.

La interfaz se comprueba en 19.5:9, 21:9, 16:9, 16:10, 4:3, 10:9 y pantalla dividida, en vertical y
horizontal. Si una pantalla deja de ser utilizable, el APK no se publica. Imágenes: rama
[capturas](https://github.com/SHARKxXx369/Motor-IDF/tree/capturas) (`capturas.yml`).

### Dos apps

| App | Qué hace | Descarga |
|---|---|---|
| IDF Motor | Instala ESP-IDF 6.1.1 (ESP32-S3) y compila en el propio dispositivo | [idf-motor.apk](https://github.com/SHARKxXx369/Motor-IDF/releases/download/fase1/idf-motor.apk) |
| IDF Studio Prueba | Editor, monitor serie y flasheo ([código](https://github.com/SHARKxXx369/ESP-IDF-Mobile)) | [idf-studio-prueba.apk](https://github.com/SHARKxXx369/Motor-IDF/releases/download/fase1/idf-studio-prueba.apk) |

## Uso (dos apps)

1. Instala los dos APK.
2. En IDF Motor instala el entorno (descarga de unos 415 MB, una sola vez) y enciende el motor.
3. En IDF Studio empareja con el código de 6 dígitos que muestra el motor.
4. Crea un proyecto, conecta la placa por USB y toca **Run**.

La primera compilación de un proyecto tarda minutos; las siguientes solo recompilan lo que cambió.

## Probado

- Galaxy Tab S10 Plus y Galaxy S25 Ultra.
- ESP32-S3 por USB nativo (SuperMini) y por puente CP2102.
- Solo ESP32-S3: el entorno no incluye las herramientas de otros chips.

## Cómo está hecho

- `app/`: IDF Motor. Ejecuta un Debian con ESP-IDF mediante `proot`.
- `imagen/`: construcción del entorno y servidor local de compilación (`127.0.0.1:8765`).
- `pruebas/`: pruebas del servidor; las de compilación real corren en GitHub Actions.
- `.github/workflows/`: publican el APK, el entorno y la versión de prueba de IDF Studio.
  Esta última se compila desde la rama indicada de ESP-IDF-Mobile y compila todas sus plantillas.

## Seguridad

No compiles ZIP de proyectos en los que no confíes: el código de compilación corre junto al
token del servidor y a tus demás proyectos.

## Software de terceros

- En el APK: `proot` (GPL-2.0 o posterior), `libtalloc` (LGPL-3.0 o posterior) y
  `libandroid-shmem` (BSD de 3 cláusulas). Los avisos se ven con el botón «Licencias» y el
  código fuente exacto se publica como `fuentes-*.tar.gz` junto al APK.
- En `rootfs.tar.gz`: Debian (cada paquete trae su licencia en `/usr/share/doc/*/copyright`;
  fuentes en https://snapshot.debian.org), ESP-IDF (Apache-2.0,
  https://github.com/espressif/esp-idf) y sus herramientas, entre ellas GCC
  (https://github.com/espressif/crosstool-NG).
