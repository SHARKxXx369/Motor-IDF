#!/usr/bin/env bash
# Arma los paquetes de chips que la app instala encima de rootfs/ (ya extraido). Corre en ARM64.
#   xtensa: bibliotecas de ESP32 y ESP32-S2 que la imagen base no trae.
#   riscv:  compilador de ESP32-C3, C6 y H2.
set -euo pipefail
RELEASE_URL=$1
T=root/.espressif/tools
en() { sudo chroot rootfs /usr/bin/env -i HOME=/root PATH=/usr/sbin:/usr/bin:/sbin:/bin bash -c "$1"; }

# Se instalan en un directorio aparte, con las mismas versiones fijadas por ESP-IDF.
en "IDF_TOOLS_PATH=/extra python3 /root/esp/esp-idf/tools/idf_tools.py install xtensa-esp-elf riscv32-esp-elf"
sudo rm -rf rootfs/extra/dist
gcc=$(cd rootfs && ls -d extra/tools/riscv32-esp-elf/*/riscv32-esp-elf/bin/riscv32-esp-elf-gcc)
echo "--- variantes RISC-V"; en "/$gcc -print-multi-lib"

sudo rm -rf paquetes && mkdir -p paquetes/xtensa paquetes/riscv
(cd rootfs/extra/tools && sudo find xtensa-esp-elf -type d \( -name esp32 -o -name esp32s2 \) -prune -print0 |
  sudo tar --null -T - -cf -) | (mkdir -p "paquetes/xtensa/$T" && sudo tar -xf - -C "paquetes/xtensa/$T")
mkdir -p "paquetes/riscv/$T" && sudo cp -a rootfs/extra/tools/riscv32-esp-elf "paquetes/riscv/$T/"

# Solo C3 (rv32imc) y C6/H2 (rv32imac con atómicas): fuera las variantes con punto flotante y otras ABI.
sudo find paquetes/riscv -type d -name 'rv32*' | while read -r d; do
  case $(basename "$d") in
    rv32imc_zicsr_zifencei|rv32imac_zicsr_zifencei_zaamo_zalrsc) ;;
    *) sudo rm -rf "$d" ;;
  esac
done
sudo find paquetes/riscv -name 'lto-dump' -o -name '*-gfortran*' | sudo xargs -r rm -f
# Fuera manuales y traducciones; los textos de licencia se quedan (GPL).
sudo find paquetes -type f \( -path '*/share/doc/*' -o -path '*/share/man/*' -o -path '*/share/info/*' -o -path '*/share/locale/*' \) \
  ! -iname 'COPYING*' ! -iname 'LICENSE*' ! -iname '*copyright*' -delete
sudo find paquetes -depth -type d -path '*/share/*' -empty -delete
sudo rm -rf rootfs/extra

# Sin información de depuración de las propias bibliotecas y del compilador: pesa más de la mitad.
sudo mkdir -p rootfs/p && sudo mount --bind paquetes rootfs/p
x=$(sudo bash -c 'cd rootfs && ls -d root/.espressif/tools/xtensa-esp-elf/*/xtensa-esp-elf/bin/xtensa-esp32s3-elf-strip')
v=$(sudo bash -c 'cd rootfs/p/riscv && ls -d root/.espressif/tools/riscv32-esp-elf/*/riscv32-esp-elf/bin/riscv32-esp-elf-strip')
en "find /p/xtensa -type f \\( -name '*.a' -o -name '*.o' \\) -print0 | xargs -0 -r -P4 -n20 /$x -g"
en "find /p/riscv -type f \\( -name '*.a' -o -name '*.o' \\) -print0 | xargs -0 -r -P4 -n20 /p/riscv/$v -g"
sudo find paquetes/riscv -type f \( -perm -u+x -o -name '*.so*' \) -print0 | while IFS= read -r -d '' f; do
  case $(file -b "$f") in "ELF 64-bit"*aarch64*) sudo strip --strip-unneeded "$f" ;; esac
done
sudo umount rootfs/p && sudo rmdir rootfs/p
sudo du -sm paquetes/*

: > chips.properties
for p in xtensa riscv; do
  sudo python3 -I scripts/dedupe.py "paquetes/$p"
  sudo tar -C "paquetes/$p" --hard-dereference --numeric-owner --owner=0 --group=0 -cf - root | gzip -9 > tmp.tar.gz
  # El nombre lleva la huella: una app ya instalada siempre encuentra el archivo que espera.
  sha=$(sha256sum tmp.tar.gz | cut -d' ' -f1); f=chips-$p-${sha:0:8}.tar.gz; mv tmp.tar.gz "$f"
  case $p in xtensa) chips=esp32,esp32s2 ;; riscv) chips=esp32c3,esp32c6,esp32h2 ;; esac
  python3 -I pruebas/revisar_tar.py "$f"
  cat >> chips.properties <<P
$p.targets=$chips
$p.url=$RELEASE_URL/$f
$p.sha256=$sha
$p.size=$(stat -c %s "$f")
$p.unpacked=$(sudo du -sb "paquetes/$p" | cut -f1)
P
done
cat chips.properties
