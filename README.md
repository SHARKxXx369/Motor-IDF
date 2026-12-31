# idf-entorno

IDF Motor: https://github.com/SHARKxXx369/idf-entorno/releases/download/fase1/idf-motor.apk

Entorno de compilación ESP-IDF que la app instala sola, sin Termux.

## Fase 0 (superada): prueba mínima

Comprueba que una app (targetSdk 35) puede ejecutar el compilador Xtensa descargado,
usando `proot` incluido en el APK, y que Android no mata una carga de 4 compilaciones paralelas.

APK: https://github.com/SHARKxXx369/idf-entorno/releases/download/fase1/idf-prueba.apk

`proot` (GPL-2.0 o posterior) se toma de los paquetes de Termux en el momento de compilar.

## Software de terceros

- En el APK: `proot` (GPL-2.0 o posterior), `libtalloc` (LGPL-3.0 o posterior) y
  `libandroid-shmem` (BSD de 3 cláusulas). Los avisos se ven con el botón «Licencias» y el
  código fuente exacto se publica como `fuentes-*.tar.gz` junto al APK.
- En `rootfs.tar.gz`: Debian (cada paquete trae su licencia en `/usr/share/doc/*/copyright`;
  fuentes en https://snapshot.debian.org), ESP-IDF (Apache-2.0,
  https://github.com/espressif/esp-idf) y sus herramientas, entre ellas GCC
  (https://github.com/espressif/crosstool-NG).
