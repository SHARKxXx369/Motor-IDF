#!/usr/bin/env python3
"""Falla si un archivo tar trae algo que podría escribir fuera del directorio donde se extrae."""
import posixpath, sys, tarfile


def fuera(ruta):
    return ruta.startswith("/") or posixpath.normpath(ruta).split("/")[0] == ".."


def revisar(archivo):
    malas, enlaces, total = [], set(), 0
    with tarfile.open(archivo, "r:*") as tar:
        for m in tar:
            total += 1
            n = posixpath.normpath(m.name)
            if fuera(m.name):
                malas.append(f"ruta fuera: {m.name}")
            if not (m.isfile() or m.isdir() or m.issym() or m.islnk()):
                malas.append(f"tipo no permitido: {m.name}")
            # Los enlaces absolutos se resuelven dentro del rootfs; los relativos no pueden salir de él.
            if m.issym() and not m.linkname.startswith("/") and \
                    fuera(posixpath.join(posixpath.dirname(n), m.linkname)):
                malas.append(f"enlace simbólico fuera: {m.name} -> {m.linkname}")
            if m.islnk() and fuera(m.linkname):
                malas.append(f"enlace duro fuera: {m.name} -> {m.linkname}")
            partes = n.split("/")
            if any("/".join(partes[:i]) in enlaces for i in range(1, len(partes))):
                malas.append(f"escribe a través de un enlace: {m.name}")
            if m.issym():
                enlaces.add(n)
    return total, malas


if __name__ == "__main__":
    total, malas = revisar(sys.argv[1])
    for x in malas[:20]:
        print("::error::" + x)
    print(f"{sys.argv[1]}: {total} entradas, {len(malas)} problemas")
    sys.exit(1 if malas else 0)
