"""Licencias y código fuente de los binarios de Termux que van dentro del APK."""
import hashlib, os, re, shutil, subprocess, tarfile, tempfile, urllib.request

RECETAS = "https://github.com/termux/termux-packages"
LICENCIAS = {"proot": "GPL-2.0 o posterior", "libtalloc": "LGPL-3.0 o posterior",
             "libandroid-shmem": "BSD de 3 cláusulas"}
TEXTOS = ["GPL-2", "GPL-3", "LGPL-3"]  # de /usr/share/common-licenses


def git(repo, *args):
    return subprocess.run(["git", "-C", repo, *args], check=True, capture_output=True, text=True).stdout


def campo(receta, nombre):
    m = re.search(rf'^TERMUX_PKG_{nombre}=(.*)$', receta, re.M)
    return m.group(1).strip().strip("\"'") if m else ""


def receta_de(repo, pkg, version):
    """Commit más reciente de la receta que produce exactamente esa versión."""
    ruta = f"packages/{pkg}/build.sh"
    for commit in git(repo, "log", "--format=%H", "--", ruta).split():
        texto = git(repo, "show", f"{commit}:{ruta}")
        rev = campo(texto, "REVISION")
        v = campo(texto, "VERSION")
        if version in ([f"{v}-{rev}"] if rev else [v, f"{v}-0"]):
            return commit, texto
    raise SystemExit(f"No encuentro la receta de {pkg} {version}")


def main(versiones, assets):
    destino = os.path.join(assets, "licencias")
    os.makedirs(destino, exist_ok=True)
    avisos = ["IDF Motor incluye estos programas de terceros, tomados de los paquetes de Termux.",
              "Cambio hecho a libproot.so: con patchelf, su dependencia libtalloc.so.2 se",
              "renombró a libtalloc.so (ver scripts/fetch_proot.py).",
              "El código fuente exacto y las recetas de compilación se publican como",
              "fuentes-*.tar.gz en la misma página de descarga que este APK:",
              "https://github.com/SHARKxXx369/idf-entorno/releases", ""]
    with tempfile.TemporaryDirectory() as tmp:
        repo = os.path.join(tmp, "recetas")
        subprocess.run(["git", "clone", "-q", "--filter=blob:none", "--no-checkout", RECETAS, repo], check=True)
        paquete = os.path.join(tmp, "fuentes")
        for pkg, version in versiones.items():
            commit, texto = receta_de(repo, pkg, version)
            carpeta = os.path.join(paquete, pkg)
            os.makedirs(os.path.join(carpeta, "receta"))
            # La carpeta de la receta incluye los parches que aplica Termux.
            for ruta in git(repo, "ls-tree", "-r", "--name-only", commit, f"packages/{pkg}").split():
                salida = os.path.join(carpeta, "receta", ruta.split("/", 2)[2])
                os.makedirs(os.path.dirname(salida), exist_ok=True)
                with open(salida, "w") as f:
                    f.write(git(repo, "show", f"{commit}:{ruta}"))
            v = campo(texto, "VERSION")
            url = campo(texto, "SRCURL").replace("${TERMUX_PKG_VERSION}", v)
            with urllib.request.urlopen(url, timeout=180) as r:
                datos = r.read()
            if hashlib.sha256(datos).hexdigest() != campo(texto, "SHA256"):
                raise SystemExit(f"SHA-256 incorrecto en el fuente de {pkg}")
            nombre = f"{pkg}-{v}" + (".zip" if url.endswith(".zip") else ".tar.gz")
            with open(os.path.join(carpeta, nombre), "wb") as f:
                f.write(datos)
            avisos += [f"{pkg} {version}", f"  Licencia: {LICENCIAS[pkg]}", f"  Fuente: {url}",
                       f"  Receta: {RECETAS}/tree/{commit}/packages/{pkg}", ""]
            aviso_propio(os.path.join(carpeta, nombre), pkg, destino)
        for t in TEXTOS:
            shutil.copy(f"/usr/share/common-licenses/{t}", os.path.join(destino, f"{t}.txt"))
        with open(os.path.join(destino, "AVISOS.txt"), "w") as f:
            f.write("\n".join(avisos))
        shutil.copytree(destino, os.path.join(paquete, "licencias"))
        # Nuestra parte: cómo se extraen y modifican los binarios que van en el APK.
        aqui = os.path.dirname(os.path.abspath(__file__))
        os.makedirs(os.path.join(paquete, "scripts"))
        for s in ("fetch_proot.py", "fuentes.py"):
            shutil.copy(os.path.join(aqui, s), os.path.join(paquete, "scripts", s))
        salida = f"fuentes-proot-{versiones['proot']}.tar.gz"
        with tarfile.open(salida, "w:gz") as tar:
            tar.add(paquete, arcname="fuentes")
        print("Fuentes:", salida)


def aviso_propio(archivo, pkg, destino):
    """Copia al APK el aviso de copyright que trae el propio código fuente."""
    buscados = {"proot": r"[^/]+/COPYING", "libandroid-shmem": r"[^/]+/LICENSE",
                "libtalloc": r"[^/]+/talloc\.c"}
    if archivo.endswith(".zip"):
        import zipfile
        with zipfile.ZipFile(archivo) as z:
            nombre = next(n for n in z.namelist() if re.fullmatch(buscados[pkg], n))
            datos = z.read(nombre)
    else:
        with tarfile.open(archivo) as t:
            nombre = next(n for n in t.getnames() if re.fullmatch(buscados[pkg], n))
            datos = t.extractfile(nombre).read()
    if pkg == "libtalloc":  # solo el encabezado con el copyright y la licencia
        datos = datos[:datos.index(b"*/") + 2]
    with open(os.path.join(destino, f"{pkg}.txt"), "wb") as f:
        f.write(datos)
