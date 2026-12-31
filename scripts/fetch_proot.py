#!/usr/bin/env python3
"""Toma proot (y sus .so) de los paquetes oficiales de Termux y los deja como jniLibs."""
import hashlib, io, os, shutil, subprocess, sys, tempfile, urllib.request

import fuentes

REPO = "https://packages.termux.dev/apt/termux-main"
PKGS = ["proot", "libtalloc", "libandroid-shmem"]
USR = "data/data/com.termux/files/usr"


def get(url):
    with urllib.request.urlopen(url, timeout=120) as r:
        return r.read()


def main(out):
    index = get(f"{REPO}/dists/stable/main/binary-aarch64/Packages").decode()
    meta = {}
    for block in index.split("\n\n"):
        f = dict(l.split(": ", 1) for l in block.splitlines() if ": " in l and not l.startswith(" "))
        if f.get("Package") in PKGS:
            meta[f["Package"]] = f
    os.makedirs(out, exist_ok=True)
    with tempfile.TemporaryDirectory() as tmp:
        for name in PKGS:
            m = meta[name]
            data = get(f"{REPO}/{m['Filename']}")
            if hashlib.sha256(data).hexdigest() != m["SHA256"]:
                sys.exit(f"SHA-256 incorrecto en {name}")
            deb = os.path.join(tmp, name + ".deb")
            open(deb, "wb").write(data)
            subprocess.run(["dpkg-deb", "-x", deb, os.path.join(tmp, "x")], check=True)
            print(name, m["Version"])
        usr = os.path.join(tmp, "x", USR)
        files = {
            "libproot.so": f"{usr}/bin/proot",
            "libproot-loader.so": f"{usr}/libexec/proot/loader",
            "libtalloc.so": f"{usr}/lib/libtalloc.so.2",
            "libandroid-shmem.so": f"{usr}/lib/libandroid-shmem.so",
        }
        for dst, src in files.items():
            shutil.copy(os.path.realpath(src), os.path.join(out, dst))
    # Android solo empaqueta archivos lib*.so: hay que renombrar la dependencia.
    subprocess.run(["patchelf", "--replace-needed", "libtalloc.so.2", "libtalloc.so",
                    os.path.join(out, "libproot.so")], check=True)
    system = {"libc.so", "libm.so", "libdl.so", "liblog.so"}
    for f in os.listdir(out):
        needed = subprocess.run(["patchelf", "--print-needed", os.path.join(out, f)],
                                capture_output=True, text=True).stdout.split()
        print(f, "->", needed)
        missing = [n for n in needed if n not in system and not os.path.exists(os.path.join(out, n))]
        if missing:
            sys.exit(f"{f}: faltan {missing}")
    # Licencias dentro del APK y código fuente de esas mismas versiones.
    fuentes.main({n: meta[n]["Version"] for n in PKGS}, os.path.join(out, "..", "..", "assets"))


main(sys.argv[1])
