# idf-entorno

IDF Motor: https://github.com/SHARKxXx369/idf-entorno/releases/download/fase1/idf-motor.apk

Entorno de compilación ESP-IDF que la app instala sola, sin Termux.

## Fase 0 (superada): prueba mínima

Comprueba que una app (targetSdk 35) puede ejecutar el compilador Xtensa descargado,
usando `proot` incluido en el APK, y que Android no mata una carga de 4 compilaciones paralelas.

APK: https://github.com/SHARKxXx369/idf-entorno/releases/download/fase1/idf-prueba.apk

`proot` (GPL-2.0) se toma de los paquetes de Termux en el momento de compilar.
