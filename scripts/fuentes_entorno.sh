#!/usr/bin/env bash
# Código fuente exacto de lo que va en rootfs/ (ya extraído) y en los paquetes de chips. Corre como root en debian:trixie.
set -euo pipefail
mkdir -p salida/debian salida/herramientas
dpkg-query --admindir=rootfs/var/lib/dpkg -W \
  -f='${binary:Package}\t${Version}\t${source:Package}\t${source:Version}\n' > salida/PAQUETES.tsv
cut -f3,4 salida/PAQUETES.tsv | sort -u > fuentes.tsv
echo "$(wc -l < salida/PAQUETES.tsv) paquetes, $(wc -l < fuentes.tsv) fuentes"
python3 -I - <<'P'
# snapshot.debian.org conserva cada versión publicada; el nombre de cada archivo es su SHA-1.
import hashlib, json, os, time, urllib.parse, urllib.request
base = "https://snapshot.debian.org"
def get(url):
    for i in range(6):
        try:
            return urllib.request.urlopen(url, timeout=180).read()
        except Exception as e:
            print("reintento", url, e, flush=True); time.sleep(10 * (i + 1))
    raise SystemExit("no pude descargar " + url)
for line in open("fuentes.tsv"):
    pkg, ver = line.rstrip("\n").split("\t")
    info = json.loads(get(f"{base}/mr/package/{pkg}/{urllib.parse.quote(ver)}/srcfiles?fileinfo=1"))
    assert info["result"], (pkg, ver)
    for r in info["result"]:
        h = r["hash"]; name = os.path.basename(info["fileinfo"][h][0]["name"])
        data = get(f"{base}/file/{h}")
        assert hashlib.sha1(data).hexdigest() == h, name
        open(f"salida/debian/{name}", "wb").write(data)
    print(pkg, ver, flush=True)
P
bajar() { curl -fsSL --retry 5 -o "salida/herramientas/$1-$2.tar.gz" "https://github.com/espressif/$1/archive/refs/tags/$2.tar.gz"; echo "$1 $2"; }
# Ramas que fija crosstool-NG esp-15.2.0_20251204 (samples/*/crosstool.config) para ambos compiladores.
bajar crosstool-NG esp-15.2.0_20251204
bajar gcc esp-15.2.0_20251204
bajar binutils-gdb esp-2.45.0_20251204
bajar newlib-esp32 esp-4.5.0_20251204
bajar picolibc esp-1.8.10_20251204
cp -r imagen scripts salida/construccion 2>/dev/null || { mkdir -p salida/construccion && cp -r imagen scripts salida/construccion/; }
cp rootfs/root/esp/esp-idf/tools/tools.json salida/herramientas/
ls rootfs/root/.espressif/tools/* > salida/herramientas/INSTALADAS.txt
cat > salida/LEEME.txt <<'T'
Código fuente correspondiente a rootfs.tar.gz y a chips-*.tar.gz de ESP-IDF Mobile.

PAQUETES.tsv    Cada paquete Debian incluido, con su versión y su paquete fuente.
debian/         Paquetes fuente exactos, con los parches de Debian, tomados de snapshot.debian.org.
herramientas/   Fuentes de GCC, binutils, newlib y picolibc, y las recetas (crosstool-NG) con que
                Espressif compila xtensa-esp-elf y riscv32-esp-elf. A los binarios solo se les quitó
                información de depuración y variantes que no se usan (ver construccion/).
construccion/   Nuestros scripts: cómo se arman el entorno y los paquetes de chips.
ESP-IDF v6.1.1 (Apache-2.0) ya va en forma de código fuente dentro de rootfs.tar.gz.
T
tar -C salida -cf - . | split -b 1900M -d -a 1 - fuentes-entorno.tar.
ls -la fuentes-entorno.tar.*
