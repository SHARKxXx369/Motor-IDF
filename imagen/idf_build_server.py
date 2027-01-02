#!/usr/bin/env python3
"""Servidor local de compilacion para ESP-IDF Mobile (solo stdlib, solo 127.0.0.1).

Uso: idf_build_server.py [--port 8765] [--jobs 4] [--idf ~/esp/esp-idf] [--new-token]
"""
import argparse, collections, hashlib, hmac, io, json, os, queue, re, secrets
import shutil, signal, subprocess, sys, threading, time, unicodedata, zipfile
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse

VERSION = "1.2"
MAX_ZIP = 32 * 1024 * 1024
MAX_UNPACKED = 128 * 1024 * 1024
MAX_FILES = 5000
MAX_LOG = 8 * 1024 * 1024
LOG_CHUNK = 256 * 1024
KEEP_JOBS = 10
MAX_QUEUE = 5
PAIR_SECONDS = 600
PAIR_TRIES = 5
NAME_RE = re.compile(r"[A-Za-z0-9_][A-Za-z0-9_-]{0,63}")
TARGET_RE = re.compile(r"esp32[a-z0-9]{0,4}")
# Generado por ESP-IDF: nunca se borra por no venir en el ZIP.
KEEP_TOP = {"build", "managed_components", "sdkconfig", "sdkconfig.old", "dependencies.lock"}
SKIP_TOP = {"build", "managed_components", ".git"}
CONFIG_NAMES = {"CMakeLists.txt", "idf_component.yml", "partitions.csv"}

ANSI_RE = re.compile(r"\x1b\[[0-9;]*[A-Za-z]")
GCC_RE = re.compile(r"^(.+?):(\d+):(?:(\d+):)?\s*(fatal error|error|warning):\s*(.+)$")
UNDEF_RE = re.compile(r"(undefined reference to .+)$")
CMAKE_RE = re.compile(r"^\s*CMake (Error|Warning|Deprecation Warning)(?: \(dev\))?"
                      r"(?: at (.+?):(\d+))?(?: \(.*\))?:\s*(.*)$")
CMAKE_WRAP_RE = re.compile(r"^\s*CMake (?:Error|(?:Deprecation )?Warning)(?: \(dev\))? at .+:\d+$")
STACK_RE = re.compile(r"^\s+(\S.*?):(\d+) \(.+\)$")
COMPONENT_CMAKE_RE = re.compile(r"(?:main|components/[^/]+)/CMakeLists\.txt")
PROGRESS_RE = re.compile(r"^\[(\d+)/(\d+)\]")
SIZE_RE = re.compile(r"\.bin binary size (0x[0-9a-f]+) bytes\. Smallest app partition is (0x[0-9a-f]+) bytes")


class ApiError(Exception):
    def __init__(self, code, message):
        super().__init__(message)
        self.code, self.message = code, message


def sha(data):
    return hashlib.sha256(data).hexdigest()


def read_zip(data):
    """Valida el ZIP y devuelve {ruta_relativa: bytes}, sin la carpeta raiz comun."""
    try:
        zf = zipfile.ZipFile(io.BytesIO(data))
        infos = [i for i in zf.infolist() if not i.is_dir()]
        if len(infos) > MAX_FILES:
            raise ApiError(413, "El ZIP tiene demasiados archivos")
        files, total, seen = {}, 0, set()
        for info in infos:
            parts = info.filename.replace("\\", "/").split("/")
            if info.filename.startswith(("/", "\\")) or ":" in parts[0] \
                    or any(p in ("", ".", "..") for p in parts) or "\0" in info.filename:
                raise ApiError(400, f"Ruta no permitida en el ZIP: {info.filename!r}")
            with zf.open(info) as f:
                content = f.read(MAX_UNPACKED - total + 1)
            total += len(content)
            if total > MAX_UNPACKED:
                raise ApiError(413, "El ZIP descomprimido es demasiado grande")
            key = tuple(unicodedata.normalize("NFC", p).lower() for p in parts)
            if key in seen:
                raise ApiError(400, f"Nombre repetido en el ZIP: {info.filename!r}")
            seen.add(key)
            files[tuple(parts)] = content
        if any(key[:i] in seen for key in seen for i in range(1, len(key))):
            raise ApiError(400, "El ZIP usa el mismo nombre para un archivo y una carpeta")
    except ApiError:
        raise
    except Exception as e:
        raise ApiError(400, f"ZIP invalido: {e}")
    if ("CMakeLists.txt",) not in files:
        roots = {p[0] for p in files}
        if len(roots) == 1 and (next(iter(roots)), "CMakeLists.txt") in files:
            files = {p[1:]: c for p, c in files.items()}
        else:
            raise ApiError(400, "Falta CMakeLists.txt en la raiz del proyecto")
    return {"/".join(p): c for p, c in files.items() if p[0] not in SKIP_TOP}


class Job:
    def __init__(self, project, target, files, clean):
        self.id = secrets.token_hex(8)
        self.project, self.target, self.files, self.clean = project, target, files, clean
        self.status = "queued"
        self.cancelled = False
        self.proc = None
        self.log = bytearray()
        self.truncated = False
        self.problems = []
        self.seen = set()
        self.cmake = self.cmake_head = None
        self.progress = None
        self.size = None
        self.hint = None
        self.artifacts = None
        self.created = time.time()
        self.started = self.finished = None
        self.lock = threading.RLock()

    def write(self, line, root=None):
        line = ANSI_RE.sub("", line.rstrip("\r\n"))
        with self.lock:
            if len(self.log) < MAX_LOG:
                self.log += (line + "\n").encode("utf-8", "replace")
            elif not self.truncated:
                self.truncated = True
                self.log += b"[log truncado]\n"
            self.parse(line, root)

    def add(self, severity, file, line, column, message, root):
        if file:
            p = os.path.normpath(os.path.join(root / "build", file)) if root else file
            if root and p.startswith(str(root) + os.sep):
                p = os.path.relpath(p, root)
            file = p
        key = (severity, file, line, message)
        if key in self.seen or len(self.problems) >= 200:
            return
        self.seen.add(key)
        self.problems.append({"file": file, "line": line, "column": column,
                              "severity": severity, "message": message})

    def parse(self, line, root):
        # CMake parte el encabezado cuando la ruta es larga: "(comando):" cae en la linea siguiente.
        if self.cmake_head:
            line, self.cmake_head = f"{self.cmake_head} {line.strip()}", None
        elif CMAKE_WRAP_RE.match(line):
            self.cmake_head = line
            return
        m = CMAKE_RE.match(line)
        if m:
            self.start_cmake(m, line, root)
            return
        if self.cmake:
            if not line.strip() or line[0].isspace() or line.startswith("Call Stack"):
                self.extend_cmake(line)
                return
            self.end_cmake(root)
        m = PROGRESS_RE.match(line)
        if m:
            self.progress = {"done": int(m[1]), "total": int(m[2])}
            return
        m = GCC_RE.match(line)
        if m:
            sev = "warning" if m[4] == "warning" else "error"
            self.add(sev, m[1], int(m[2]), int(m[3]) if m[3] else None, m[5], root)
            return
        if "undefined reference to" in line:
            msg = UNDEF_RE.search(line)[1]
            loc = re.search(r"([^\s:()]+\.(?:c|cc|cpp|cxx|S)):(\d+)", line)
            self.add("error", loc[1] if loc else None, int(loc[2]) if loc else None, None, msg, root)
            return
        m = SIZE_RE.search(line)
        if m:
            self.size = {"app_bytes": int(m[1], 16), "partition_bytes": int(m[2], 16)}

    # ESP-IDF ejecuta un CMake dentro de otro y muestra toda la salida interna, avisos incluidos,
    # como texto del error externo. Interesa el error interno, no la primera linea.
    def start_cmake(self, m, line, root):
        outer = None
        if line[0].isspace() and self.cmake:
            outer = self.cmake["outer"] or self.cmake
            if self.cmake is not outer:
                self.add_cmake(self.cmake, root)
        else:
            self.end_cmake(root)
        self.cmake = {"error": m[1] == "Error", "outer": outer, "found": False, "file": m[2],
                      "line": int(m[3]) if m[3] else None,
                      "message": [m[4].strip()] if m[4].strip() else [], "closed": False, "stack": []}

    def extend_cmake(self, line):
        c, text = self.cmake, line.strip()
        if text.startswith("Call Stack"):
            c["closed"] = "stack"
        elif c["closed"] == "stack":
            m = STACK_RE.match(line)
            if m:
                c["stack"].append((m[1], int(m[2])))
        elif not text:
            c["closed"] = bool(c["message"])
        elif not c["closed"]:
            c["message"].append(text)

    def end_cmake(self, root):
        c, self.cmake = self.cmake, None
        if not c:
            return
        self.add_cmake(c, root)
        outer = c["outer"]
        if outer and outer["error"] and not outer["found"]:  # solo envolvia avisos
            outer.update(outer=None, stack=c["stack"],
                         message=["ESP-IDF no pudo configurar el proyecto. Revisa el registro completo."])
            self.add_cmake(outer, root)

    def add_cmake(self, c, root):
        if not c["error"]:
            return
        if c["outer"]:
            c["outer"]["found"] = True
        file, line = c["file"], c["line"]
        places = [(file, line)] if file else []
        for f, n in places + c["stack"]:
            p = os.path.normpath(os.path.join(root, f)) if root else f
            if root and p.startswith(str(root) + os.sep) and not p.startswith(str(root / "build") + os.sep):
                file, line = p, n  # el punto del proyecto que lo provoco, no el interior de ESP-IDF
                break
        else:
            if file and root:
                file = os.path.normpath(os.path.join(root, file))
        self.add("error", file, line, None, " ".join(c["message"])[:600] or "Error de CMake", root)

    def view(self, offset):
        with self.lock:
            end = len(self.log)
            offset = max(0, min(offset, end))
            chunk = bytes(self.log[offset:offset + LOG_CHUNK])
            # No partir un caracter UTF-8: cortar en el ultimo salto de linea.
            if offset + len(chunk) < end:
                chunk = chunk[:chunk.rfind(b"\n") + 1] or chunk
            now = self.finished or time.time()
            # El enlazador repite cada simbolo sin ubicacion; se oculta si ya hay una con linea.
            located = {p["message"] for p in self.problems if p["file"]}
            shown = [p for p in self.problems if p["file"] or p["message"] not in located]
            return {
                "job_id": self.id, "project": self.project, "target": self.target,
                "status": self.status, "cancelled": self.cancelled,
                "log": chunk.decode("utf-8", "replace"),
                "next_offset": offset + len(chunk),
                "log_complete": self.finished is not None and offset + len(chunk) == end,
                "progress": self.progress,
                "errors": [p for p in shown if p["severity"] == "error"],
                "warnings": [p for p in shown if p["severity"] == "warning"],
                "size": self.size, "hint": self.hint,
                "elapsed_s": round(now - self.started, 1) if self.started else 0,
            }


class Builder:
    def __init__(self, home, idf, jobs, use_current_env):
        self.home, self.idf, self.njobs = home, idf, jobs
        self.projects, self.state = home / "projects", home / "state"
        self.projects.mkdir(parents=True, exist_ok=True)
        self.state.mkdir(parents=True, exist_ok=True)
        self.packs = self.read_packs()
        self.refreshing = threading.Lock()
        # Una compilacion no empieza mientras se recargan las herramientas, ni al reves.
        self.packs_seen = self.pack_signature()
        self.register_packs()
        self.env = dict(os.environ) if use_current_env else self.load_env()
        self.env.setdefault("IDF_PATH", str(idf))
        self.env["PYTHONUNBUFFERED"] = "1"
        self.idf_version = self.read_version()
        self.targets = self.read_targets()
        self.jobs = collections.OrderedDict()
        self.queue = queue.Queue()
        self.current = None
        self.lock = threading.RLock()
        threading.Thread(target=self.worker, daemon=True).start()

    def load_env(self):
        export = self.idf / "export.sh"
        if not export.is_file():
            sys.exit(f"No encuentro {export}. Usa --idf RUTA.")
        r = subprocess.run(["bash", "-c", '. "$1" >&2 && env -0', "_", str(export)],
                           stdin=subprocess.DEVNULL, capture_output=True)
        if r.returncode:
            sys.exit("Fallo export.sh:\n" + r.stderr.decode("utf-8", "replace")[-3000:])
        return dict(kv.split("=", 1) for kv in r.stdout.decode("utf-8", "replace").split("\0") if "=" in kv)

    @staticmethod
    def tools_dir():
        return Path(os.environ.get("IDF_TOOLS_PATH") or Path.home() / ".espressif")

    def read_packs(self):
        """Paquetes de chips que instala la app: un archivo por paquete; la primera linea son sus chips."""
        found = set()
        for f in (self.tools_dir() / "chips").glob("*.txt"):
            try:
                found.update(t for t in f.read_text().split("\n")[0].split(",") if TARGET_RE.fullmatch(t))
            except OSError:
                pass
        return frozenset(found)

    def pack_signature(self):
        """Cambia tambien cuando se actualiza un paquete con los mismos chips."""
        sig = []
        for f in sorted((self.tools_dir() / "chips").glob("*.txt")):
            try:
                sig.append((f.name, f.read_text()))
            except OSError:
                pass
        return sig

    def register_packs(self):
        """export.sh solo carga las herramientas de los chips anotados en idf-env.json."""
        path = self.tools_dir() / "idf-env.json"
        if not self.packs:
            return
        try:
            data = json.loads(path.read_text())
            for e in data["idfInstalled"].values():
                if os.path.realpath(e.get("path", "")) == os.path.realpath(self.idf):
                    e["targets"] = sorted(set(e.get("targets", [])) | self.packs)
            tmp = path.with_suffix(".nuevo")
            tmp.write_text(json.dumps(data, indent=2))
            tmp.replace(path)
        except (OSError, ValueError, KeyError, AttributeError) as e:
            print(f"No pude registrar los chips nuevos: {e}", flush=True)

    def refresh_packs(self):
        """Carga los chips recien instalados sin reiniciar el servidor. No bloquea a quien pregunta."""
        if self.current is not None or self.pack_signature() == self.packs_seen or not self.refreshing.acquire(blocking=False):
            return
        if self.current is not None:  # empezo una compilacion entre la pregunta y el cerrojo
            self.refreshing.release()
            return
        def work():
            try:
                self.packs_seen = self.pack_signature()
                self.packs = self.read_packs()
                self.register_packs()
                env = self.load_env()
                env.setdefault("IDF_PATH", str(self.idf))
                env["PYTHONUNBUFFERED"] = "1"
                self.env = env
                self.targets = self.read_targets()
                print(f"Chips disponibles: {', '.join(self.targets)}", flush=True)
            except BaseException as e:
                print(f"No pude cargar los chips nuevos: {e}", flush=True)
            finally:
                self.refreshing.release()
        threading.Thread(target=work, daemon=True).start()

    def read_version(self):
        try:
            t = (self.idf / "tools/cmake/version.cmake").read_text()
            return ".".join(re.search(rf"IDF_VERSION_{k}\s+(\d+)", t)[1] for k in ("MAJOR", "MINOR", "PATCH"))
        except (OSError, TypeError):
            return "unknown"

    def read_targets(self):
        """Chips cuyas herramientas se instalaron (install.sh los anota en idf-env.json)."""
        base = Path(self.env.get("IDF_TOOLS_PATH") or Path.home() / ".espressif")
        try:
            found = set()
            for e in json.loads((base / "idf-env.json").read_text())["idfInstalled"].values():
                if os.path.realpath(e.get("path", "")) == os.path.realpath(self.idf):
                    found.update(e.get("targets", []))
            if "all" in found:
                return ["esp32", "esp32c3", "esp32c6", "esp32h2", "esp32s2", "esp32s3"]
            return sorted(found)
        except (OSError, ValueError, KeyError, AttributeError):
            # Sin metadatos no se anuncian chips que quiza no esten instalados.
            return []

    def submit(self, job):
        with self.lock:
            if self.queue.qsize() >= MAX_QUEUE:
                raise ApiError(429, "Hay demasiadas compilaciones en cola")
            self.jobs[job.id] = job
            for jid in [j.id for j in self.jobs.values() if j.finished][:-KEEP_JOBS]:
                del self.jobs[jid]
            self.queue.put(job)

    def cancel(self, job):
        with job.lock:
            if job.finished:
                return
            job.cancelled = True
            if job.status == "queued":
                job.status, job.finished = "failed", time.time()
                job.write("Cancelado antes de empezar.")
            elif job.proc:
                self.kill(job.proc)

    @staticmethod
    def kill(proc):
        def stop(sig):
            try:
                os.killpg(proc.pid, sig)
            except ProcessLookupError:
                pass
        stop(signal.SIGTERM)
        t = threading.Timer(4, lambda: proc.poll() is None and stop(signal.SIGKILL))
        t.daemon = True
        t.start()

    def shutdown(self):
        job = self.current
        if job and job.proc and job.proc.poll() is None:
            job.cancelled = True
            try:
                os.killpg(job.proc.pid, signal.SIGKILL)
            except ProcessLookupError:
                pass

    def worker(self):
        while True:
            job = self.queue.get()
            with job.lock:
                if job.finished:
                    continue
                job.status, job.started = "running", time.time()
            with self.refreshing:
                self.current = job
            ok = False
            try:
                ok = self.build(job)
            except Exception as e:
                job.write(f"Error del servidor: {type(e).__name__}: {e}")
            with job.lock:
                job.proc, job.files = None, None
                if job.cancelled:
                    ok = False
                    job.write("Compilacion cancelada.")
                job.status = "success" if ok else "failed"
                job.finished = time.time()
            self.current = None
            print(f"[{time.strftime('%H:%M:%S')}] {job.project}: {job.status} "
                  f"({job.finished - job.started:.1f} s)", flush=True)

    def sync(self, job, root, old):
        """Escribe solo lo que cambio (para compilar incremental). True si hay que reconfigurar."""
        new = {p: sha(c) for p, c in job.files.items()}
        known = old.get("files", {})
        reconf = set(new) != set(known)
        for path in list(root.rglob("*")):
            rel = path.relative_to(root)
            if rel.parts[0] in KEEP_TOP or (path.is_dir() and not path.is_symlink()):
                continue
            if rel.as_posix() not in new:
                path.unlink()
        for d in sorted((p for p in root.rglob("*") if p.is_dir() and not p.is_symlink()), reverse=True):
            if d.relative_to(root).parts[0] not in KEEP_TOP and not any(d.iterdir()):
                d.rmdir()
        for rel, content in job.files.items():
            dst = root / rel
            # ESP-IDF reescribe sdkconfig: se compara con lo ultimo enviado, no con el disco.
            if rel == "sdkconfig" and dst.exists() and known.get(rel) == new[rel]:
                continue
            if dst.is_file() and dst.read_bytes() == content:
                continue
            if dst.is_dir():
                shutil.rmtree(dst)
            dst.parent.mkdir(parents=True, exist_ok=True)
            dst.write_bytes(content)
            name = dst.name
            if name in CONFIG_NAMES or name.startswith(("sdkconfig", "Kconfig")) or name.endswith((".cmake", ".csv")):
                reconf = True
        defaults = lambda m: {p: h for p, h in m.items() if p.startswith("sdkconfig.defaults")}
        dropped = "sdkconfig" in known and "sdkconfig" not in new
        if "sdkconfig" not in new and (dropped or defaults(new) != defaults(known)):
            (root / "sdkconfig").unlink(missing_ok=True)
            reconf = True
        return reconf, new

    @staticmethod
    def check_cmake(job):
        """Detecta el CMakeLists.txt de la raiz y el de un componente intercambiados."""
        for path, content in job.files.items():
            if path != "CMakeLists.txt" and not COMPONENT_CMAKE_RE.fullmatch(path):
                continue
            is_root = path == "CMakeLists.txt"
            bad = r"\s*idf_component_register\s*\(" if is_root else r"\s*include\s*\(.*project\.cmake"
            for n, line in enumerate(content.decode("utf-8", "replace").splitlines(), 1):
                if re.match(bad, line):
                    msg = (f"{path} tiene el contenido de un componente; aqui van include(...project.cmake) y project(...)."
                           if is_root else
                           f"{path} tiene el contenido del CMakeLists.txt de la raiz; aqui va idf_component_register(...).")
                    job.add("error", path, n, None, msg, None)
                    job.hint = "Hay dos archivos CMakeLists.txt: uno en la raiz y otro en main. Revisa que no esten cambiados."
                    job.write("Error: " + msg)
                    return False
        return True

    def build(self, job):
        if not self.check_cmake(job):
            return False
        root = (self.projects / job.project).resolve()
        root.mkdir(exist_ok=True)
        meta = self.state / f"{job.project}.json"
        try:
            old = json.loads(meta.read_text())
        except (OSError, ValueError):
            old = {}
        if job.clean or old.get("target") != job.target:
            shutil.rmtree(root / "build", ignore_errors=True)
            (root / "sdkconfig").unlink(missing_ok=True)
        # Se invalida antes de tocar archivos: si muere aqui, la proxima vez reconfigura.
        meta.unlink(missing_ok=True)
        reconf, hashes = self.sync(job, root, old)
        # "configured" solo se guarda tras un reconfigure correcto.
        reconf |= not old.get("configured") or not (root / "build/build.ninja").is_file() \
            or not (root / "sdkconfig").is_file()
        save = lambda done: meta.write_text(json.dumps({"target": job.target, "files": hashes, "configured": done}))
        save(False)
        env = dict(self.env, IDF_TARGET=job.target)
        if reconf:
            job.write(f"== Configurando {job.project} para {job.target} ==")
            idf_py = [self.env.get("PYTHON", "python"), str(self.idf / "tools/idf.py")]
            if self.run(job, idf_py + ["reconfigure"], root, env):
                return False
        save(True)
        job.write(f"== Compilando con {self.njobs} procesos ==")
        if self.run(job, ["ninja", "-C", "build", f"-j{self.njobs}"], root, env):
            return False
        job.artifacts = self.pack(root / "build")
        return True

    def run(self, job, cmd, root, env):
        with job.lock:
            if job.cancelled:
                return 1
            job.proc = subprocess.Popen(cmd, cwd=root, env=env, stdin=subprocess.DEVNULL,
                                        stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                                        start_new_session=True, text=True, errors="replace",
                                        bufsize=1)
        for line in job.proc.stdout:
            job.write(line, root)
        rc = job.proc.wait()
        with job.lock:
            job.end_cmake(root)
        text = job.log.lower()
        if rc and not job.cancelled:
            if rc in (-9, 137) or b"signal 9" in text or b"killed" in text:
                job.hint = ("Android mato un proceso. Reinicia el servidor con --jobs 2 y revisa que "
                            "las restricciones de procesos secundarios esten desactivadas.")
            elif b"no space left" in text:
                job.hint = "No queda espacio en la tableta."
            elif re.search(rb"cannot establish a connection|connection error|name resolution|"
                           rb"failed to establish a new connection|max retries exceeded", text):
                job.hint = "No se pudieron descargar los componentes. Revisa la conexion a internet."
            job.write(f"El proceso termino con codigo {rc}.")
        return rc

    @staticmethod
    def pack(build):
        args_bytes = (build / "flasher_args.json").read_bytes()
        args = json.loads(args_bytes)
        out = io.BytesIO()
        with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as z:
            z.writestr("flasher_args.json", args_bytes)
            for rel in sorted(set(args["flash_files"].values())):
                p = (build / rel).resolve()
                if not p.is_relative_to(build.resolve()):
                    raise ValueError(f"Artefacto fuera de build: {rel}")
                z.write(p, rel)
        return out.getvalue()

    def decode(self, project, addresses):
        """Traduce direcciones de un Backtrace a funcion y archivo:linea."""
        build = self.projects / project / "build"
        try:
            desc = json.loads((build / "project_description.json").read_text())
        except (OSError, ValueError):
            raise ApiError(404, "Ese proyecto no se ha compilado")
        elf = build / desc["app_elf"]
        if not elf.is_file():
            raise ApiError(404, "No existe el ELF; compila de nuevo")
        tool = desc.get("monitor_toolprefix", "xtensa-esp32s3-elf-") + "addr2line"
        try:
            r = subprocess.run([tool, "-fiaCe", str(elf), *addresses], env=self.env,
                               capture_output=True, text=True, timeout=30)
        except (OSError, subprocess.TimeoutExpired) as e:
            raise ApiError(500, f"addr2line fallo: {e}")
        frames, root = [], str(self.projects.resolve() / project) + "/"
        addr, lines = None, r.stdout.splitlines()
        i = 0
        while i < len(lines):
            if re.fullmatch(r"0x[0-9a-f]+", lines[i]):
                addr = lines[i]
                i += 1
                continue
            func, loc = lines[i], lines[i + 1] if i + 1 < len(lines) else "??:0"
            i += 2
            f, _, n = loc.split(" (")[0].rpartition(":")
            frames.append({"address": addr, "function": func,
                           "file": None if f == "??" else f.removeprefix(root),
                           "line": int(n) if n.isdigit() and n != "0" else None})
        return frames


class Auth:
    def __init__(self, home, reset):
        path = home / "token"
        if reset or not path.is_file():
            fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
            with os.fdopen(fd, "w") as f:
                f.write(secrets.token_urlsafe(32))
        self.token = path.read_text().strip()
        self.code = f"{secrets.randbelow(10**6):06d}"
        self.expires = time.time() + PAIR_SECONDS
        self.tries = PAIR_TRIES
        self.lock = threading.Lock()

    def pair(self, code):
        with self.lock:
            if self.tries <= 0 or time.time() > self.expires:
                raise ApiError(410, "Codigo vencido. Reinicia el servidor para obtener otro.")
            self.tries -= 1
            if not hmac.compare_digest(re.sub(r"\D", "", str(code)).encode(), self.code.encode()):
                raise ApiError(403, f"Codigo incorrecto. Intentos restantes: {self.tries}")
            self.tries = 0
            print("App emparejada.", flush=True)
            return self.token

    def check(self, header):
        return hmac.compare_digest((header or "").encode(), f"Bearer {self.token}".encode())


class Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"
    timeout = 60
    builder = auth = None

    def log_message(self, *_):
        pass

    def reply(self, code, body, ctype="application/json; charset=utf-8"):
        data = body if isinstance(body, bytes) else json.dumps(body, ensure_ascii=False).encode()
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "no-store")
        if self.close_connection:
            self.send_header("Connection", "close")
        self.end_headers()
        self.wfile.write(data)

    def body(self, limit):
        try:
            n = int(self.headers["Content-Length"])
        except (TypeError, ValueError):
            raise ApiError(411, "Falta Content-Length")
        if not 0 <= n <= limit:
            raise ApiError(413, "Peticion demasiado grande")
        data = self.rfile.read(n)
        if len(data) != n:
            raise ApiError(400, "Peticion incompleta")
        self.consumed = True
        return data

    def json_body(self):
        try:
            v = json.loads(self.body(65536))
        except ValueError:
            raise ApiError(400, "JSON invalido")
        if not isinstance(v, dict):
            raise ApiError(400, "Se esperaba un objeto JSON")
        return v

    def handle_request(self):
        self.consumed = self.command == "GET"
        try:
            result = self.route()
        except ApiError as e:
            if not self.consumed:
                self.close_connection = True
            result = (e.code, {"error": e.message})
        except (ConnectionError, TimeoutError):
            self.close_connection = True
            return
        except Exception as e:
            self.close_connection = True
            result = (500, {"error": f"{type(e).__name__}: {e}"})
        try:
            self.reply(*result)
        except (ConnectionError, TimeoutError):
            self.close_connection = True

    do_GET = do_POST = handle_request

    def route(self):
        # Una pagina web abierta en el navegador no debe poder usar este servidor.
        if (self.headers.get("Host") or "").rsplit(":", 1)[0] not in ("127.0.0.1", "localhost"):
            raise ApiError(403, "Host no permitido")
        if self.headers.get("Origin"):
            raise ApiError(403, "No se aceptan peticiones de navegador")
        url = urlparse(self.path)
        q = {k: v[0] for k, v in parse_qs(url.query).items()}
        parts = url.path.strip("/").split("/")
        route = (self.command, parts[0], len(parts))
        if route == ("POST", "pair", 1):
            return 200, {"token": self.auth.pair(self.json_body().get("code", ""))}
        authed = self.auth.check(self.headers.get("Authorization"))
        if route == ("GET", "health", 1) and not self.headers.get("Authorization"):
            return 200, {"service": "idf-build-server", "server_version": VERSION, "paired": False}
        if not authed:
            raise ApiError(401, "Token invalido o ausente")
        b = self.builder
        if route == ("GET", "health", 1):
            b.refresh_packs()
            cur = b.current
            return 200, {"service": "idf-build-server", "server_version": VERSION, "paired": True,
                         "idf_version": b.idf_version, "targets": b.targets, "busy": cur is not None,
                         "current_job": cur.id if cur else None, "jobs": b.njobs}
        if route == ("POST", "build", 1):
            name, target = q.get("project", ""), q.get("target", "")
            if not NAME_RE.fullmatch(name):
                raise ApiError(400, "Nombre de proyecto invalido")
            if not TARGET_RE.fullmatch(target) or target not in b.targets:
                found = ", ".join(b.targets) or "ninguno detectado; reinstala el entorno"
                raise ApiError(400, f"Chip no instalado: {target}. Disponibles: {found}")
            job = Job(name, target, read_zip(self.body(MAX_ZIP)), q.get("clean") == "1")
            b.submit(job)
            return 202, {"job_id": job.id}
        if route == ("POST", "decode", 1):
            v = self.json_body()
            name, addrs = v.get("project"), v.get("addresses")
            if not isinstance(name, str) or not NAME_RE.fullmatch(name):
                raise ApiError(400, "Nombre de proyecto invalido")
            if not isinstance(addrs, list) or not 0 < len(addrs) <= 100 or \
                    not all(isinstance(a, str) and re.fullmatch(r"0x[0-9a-fA-F]{1,8}", a) for a in addrs):
                raise ApiError(400, "Lista de direcciones invalida")
            return 200, {"frames": b.decode(name, addrs)}
        if parts[0] == "build" and len(parts) in (2, 3):
            job = b.jobs.get(parts[1])
            if not job:
                raise ApiError(404, "Trabajo no encontrado")
            if self.command == "GET" and len(parts) == 2:
                try:
                    off = int(q.get("offset", "0"))
                except ValueError:
                    raise ApiError(400, "offset invalido")
                return 200, job.view(off)
            if self.command == "GET" and parts[2] == "artifacts":
                if job.status != "success":
                    raise ApiError(409, "La compilacion no ha terminado bien")
                return 200, job.artifacts, "application/zip"
            if self.command == "POST" and parts[2] == "cancel":
                if int(self.headers.get("Content-Length") or 0):
                    self.body(1024)
                self.consumed = True
                b.cancel(job)
                return 200, {"status": job.status, "cancelled": job.cancelled}
        raise ApiError(404, "Ruta no encontrada")


class Server(ThreadingHTTPServer):
    daemon_threads = True

    def handle_error(self, request, client_address):
        # La app cierra conexiones reutilizables sin avisar; no es un fallo.
        if not isinstance(sys.exc_info()[1], (ConnectionError, TimeoutError)):
            super().handle_error(request, client_address)


def main():
    ap = argparse.ArgumentParser(description="Servidor local de compilacion para ESP-IDF Mobile")
    ap.add_argument("--port", type=int, default=8765)
    ap.add_argument("--jobs", type=int, default=4, help="procesos en paralelo")
    ap.add_argument("--idf", default=os.environ.get("IDF_PATH") or "~/esp/esp-idf")
    ap.add_argument("--home", default="~/.idf-mobile")
    ap.add_argument("--new-token", action="store_true", help="invalida el emparejamiento anterior")
    ap.add_argument("--current-env", action="store_true", help=argparse.SUPPRESS)
    a = ap.parse_args()
    home = Path(a.home).expanduser()
    home.mkdir(mode=0o700, parents=True, exist_ok=True)
    try:
        server = Server(("127.0.0.1", a.port), Handler)
    except OSError as e:
        sys.exit(f"No puedo usar el puerto {a.port} ({e.strerror}). Quiza el servidor ya esta abierto.")
    print("Cargando ESP-IDF...", flush=True)
    Handler.builder = Builder(home, Path(a.idf).expanduser(), max(1, a.jobs), a.current_env)
    Handler.auth = Auth(home, a.new_token)
    b = Handler.builder
    print(f"\nESP-IDF {b.idf_version} | chips: {', '.join(b.targets)}\n"
          f"Servidor listo en http://127.0.0.1:{a.port}\n\n"
          f"   Codigo para emparejar: {Handler.auth.code[:3]} {Handler.auth.code[3:]}\n\n"
          "(solo la primera vez; vence en 10 min)\nDeja esta sesion abierta. Ctrl+C para salir.", flush=True)
    signal.signal(signal.SIGTERM, lambda *_: (_ for _ in ()).throw(KeyboardInterrupt()))
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\nCerrando...")
    finally:
        b.shutdown()


if __name__ == "__main__":
    main()
