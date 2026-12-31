#!/usr/bin/env bash
# Arma rootfs.tar.gz (Debian arm64 + ESP-IDF completo para ESP32-S3). Corre en un runner ARM64.
set -euo pipefail
RELEASE_URL=$1

docker build -t idf-rootfs imagen
sudo rm -rf rootfs && mkdir rootfs
id=$(docker create idf-rootfs)
docker export "$id" | sudo tar -x -C rootfs
docker rm "$id" >/dev/null
echo "nameserver 1.1.1.1" | sudo tee rootfs/etc/resolv.conf >/dev/null

sudo python3 -I scripts/dedupe.py rootfs

echo "--- Qué pesa (MB) ---"
sudo bash -c 'du -xsm rootfs/usr rootfs/root/esp/esp-idf rootfs/root/.espressif/tools/* rootfs/root/.espressif/python_env'
sudo du -xm --max-depth=1 rootfs/root/esp/esp-idf/components | sort -rn | head -12

# Prueba final sobre el árbol ya recortado, sin red: si algo se rompió, falla aquí.
sudo cp -a rootfs rootfs-prueba
sudo unshare -n -m bash -c '
  set -e
  mount --rbind /dev rootfs-prueba/dev
  mount -t proc proc rootfs-prueba/proc
  chroot rootfs-prueba /usr/bin/env -i HOME=/root PATH=/usr/sbin:/usr/bin:/sbin:/bin bash -c "
    set -e
    . /root/esp/esp-idf/export.sh
    cp -r /root/esp/esp-idf/examples/get-started/hello_world /tmp/h && cd /tmp/h
    idf.py set-target esp32s3 >/dev/null && idf.py build | tail -5
    test -s build/hello_world.bin
    python3 /opt/idf-server/idf_build_server.py --help >/dev/null"'
sudo rm -rf rootfs-prueba

unpacked=$(sudo du -sb rootfs | cut -f1)
# --hard-dereference: red de seguridad; dedupe.py ya quitó los enlaces duros.
sudo tar -C rootfs --hard-dereference --numeric-owner --exclude='./proc/*' --exclude='./dev/*' --exclude='./.dockerenv' -cf - . | gzip -6 > rootfs.tar.gz

mkdir -p app/src/main/assets
cat > app/src/main/assets/rootfs.properties <<P
url=$RELEASE_URL/rootfs.tar.gz
sha256=$(sha256sum rootfs.tar.gz | cut -d' ' -f1)
size=$(stat -c %s rootfs.tar.gz)
unpacked=$unpacked
P
cat app/src/main/assets/rootfs.properties
