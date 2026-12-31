#!/usr/bin/env bash
# Arma rootfs.tar.gz (Debian arm64 mínimo + compilador Xtensa) y su rootfs.properties.
set -euo pipefail
TC_URL=https://github.com/espressif/crosstool-NG/releases/download/esp-15.2.0_20251204/xtensa-esp-elf-15.2.0_20251204-aarch64-linux-gnu.tar.xz
TC_SHA=c8a8255009803036ba3def98a97a7134ee5a8ac5db048425e126fcf07f27ce1c   # tools.json de ESP-IDF v6.1.1
RELEASE_URL=$1

curl -fL --retry 3 -o tc.tar.xz "$TC_URL"
echo "$TC_SHA  tc.tar.xz" | sha256sum -c

sudo rm -rf rootfs && mkdir rootfs
docker pull --platform linux/arm64 debian:trixie-slim
id=$(docker create --platform linux/arm64 debian:trixie-slim)
docker export "$id" | sudo tar -x -C rootfs
docker rm "$id" >/dev/null
sudo mkdir -p rootfs/opt
sudo tar -xJf tc.tar.xz -C rootfs/opt
test -x rootfs/opt/xtensa-esp-elf/bin/xtensa-esp32s3-elf-gcc
echo "nameserver 1.1.1.1" | sudo tee rootfs/etc/resolv.conf >/dev/null

unpacked=$(sudo du -sb --count-links rootfs | cut -f1)
# --hard-dereference: Android no permite crear enlaces duros en la carpeta de una app.
sudo tar -C rootfs --hard-dereference --numeric-owner --exclude='./dev/*' --exclude='./.dockerenv' -cf - . | gzip -9 > rootfs.tar.gz

mkdir -p app/src/main/assets
cat > app/src/main/assets/rootfs.properties <<P
url=$RELEASE_URL/rootfs.tar.gz
sha256=$(sha256sum rootfs.tar.gz | cut -d' ' -f1)
size=$(stat -c %s rootfs.tar.gz)
unpacked=$unpacked
P
cat app/src/main/assets/rootfs.properties
