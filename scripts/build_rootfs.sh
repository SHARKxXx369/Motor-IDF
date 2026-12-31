#!/usr/bin/env bash
# Arma rootfs.tar.gz (Debian arm64 + ESP-IDF completo para ESP32-S3). Corre en un runner ARM64.
set -euo pipefail
RELEASE_URL=$1

docker build -t idf-rootfs imagen
# Prueba sin red: si la poda rompió algo, falla aquí y no en la tablet.
docker run --rm --network none idf-rootfs bash -c '
  set -e
  . /root/esp/esp-idf/export.sh >/dev/null
  cp -r /root/esp/esp-idf/examples/get-started/hello_world /tmp/h && cd /tmp/h
  idf.py set-target esp32s3 >/dev/null && idf.py build | tail -5
  test -s build/hello_world.bin
  python3 /opt/idf-server/idf_build_server.py --help >/dev/null'

sudo rm -rf rootfs && mkdir rootfs
id=$(docker create idf-rootfs)
docker export "$id" | sudo tar -x -C rootfs
docker rm "$id" >/dev/null
echo "nameserver 1.1.1.1" | sudo tee rootfs/etc/resolv.conf >/dev/null

unpacked=$(sudo du -sb --count-links rootfs | cut -f1)
# --hard-dereference: Android no permite crear enlaces duros en la carpeta de una app.
sudo tar -C rootfs --hard-dereference --numeric-owner --exclude='./dev/*' --exclude='./.dockerenv' -cf - . | gzip -6 > rootfs.tar.gz

mkdir -p app/src/main/assets
cat > app/src/main/assets/rootfs.properties <<P
url=$RELEASE_URL/rootfs.tar.gz
sha256=$(sha256sum rootfs.tar.gz | cut -d' ' -f1)
size=$(stat -c %s rootfs.tar.gz)
unpacked=$unpacked
P
cat app/src/main/assets/rootfs.properties
