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

# Solo C3 (rv32imc) y C6/H2 (rv32imac): fuera las variantes con punto flotante y otras ABI.
sudo find paquetes/riscv -type d -name 'rv32*' | while read -r d; do
  case $(basename "$d") in
    rv32imc_zicsr_zifencei|rv32imac_zicsr_zifencei) ;;
    *) sudo rm -rf "$d" ;;
  esac
done
sudo find paquetes/riscv -name 'lto-dump' -o -name '*-gfortran*' | sudo xargs -r rm -f
sudo find paquetes -type d -path '*/share/*' \( -name doc -o -name man -o -name info -o -name locale \) -prune -exec rm -rf {} +
sudo rm -rf rootfs/extra

: > chips.properties
for p in xtensa riscv; do
  sudo python3 -I scripts/dedupe.py "paquetes/$p"
  sudo tar -C "paquetes/$p" --hard-dereference --numeric-owner --owner=0 --group=0 -cf - root | gzip -6 > "chips-$p.tar.gz"
  case $p in xtensa) chips=esp32,esp32s2 ;; riscv) chips=esp32c3,esp32c6,esp32h2 ;; esac
  cat >> chips.properties <<P
$p.targets=$chips
$p.url=$RELEASE_URL/chips-$p.tar.gz
$p.sha256=$(sha256sum "chips-$p.tar.gz" | cut -d' ' -f1)
$p.size=$(stat -c %s "chips-$p.tar.gz")
$p.unpacked=$(sudo du -sb "paquetes/$p" | cut -f1)
P
done
cat chips.properties
