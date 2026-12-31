#!/usr/bin/env python3
"""Prueba de punta a punta del servidor dentro del rootfs publicado (empareja, compila, errores)."""
import io, json, pathlib, re, sys, time, urllib.request, zipfile

log, project = pathlib.Path(sys.argv[1]), pathlib.Path(sys.argv[2])
base, token = "http://127.0.0.1:8765", None


def call(path, data=None, raw=False):
    req = urllib.request.Request(base + path, data=data)
    if token:
        req.add_header("Authorization", "Bearer " + token)
    body = urllib.request.urlopen(req, timeout=60).read()
    return body if raw else json.loads(body)


for _ in range(180):
    m = re.search(r"emparejar: (\d{3}) (\d{3})", log.read_text() if log.exists() else "")
    if m:
        break
    time.sleep(1)
else:
    sys.exit("el servidor no arrancó:\n" + log.read_text())
token = call("/pair", json.dumps({"code": m[1] + m[2]}).encode())["token"]


def build(extra="", name="hello"):
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        for f in project.rglob("*"):
            if f.is_file():
                text = f.read_bytes() + (extra.encode() if f.name == "hello_world_main.c" else b"")
                z.writestr(str(f.relative_to(project)), text)
    job = call(f"/build?project={name}&target=esp32s3", buf.getvalue())["job_id"]
    while True:
        st = call(f"/build/{job}?offset=0")
        if st["log_complete"]:
            return job, st
        time.sleep(2)


job, st = build()
if st["status"] != "success":
    sys.exit(st["log"][-4000:])
files = zipfile.ZipFile(io.BytesIO(call(f"/build/{job}/artifacts", raw=True))).namelist()
assert any(f.endswith("flasher_args.json") for f in files), files
print("compilación OK", st["elapsed_s"], "s", files)
j2, s2 = build(name="otro_proyecto")
assert s2["status"] == "success", s2["log"][-4000:]
import subprocess
for n, x in (("hello", st), ("otro_proyecto", s2)):
    print(n, "|", [l for l in x["log"].splitlines() if "ccache" in l.lower()][:3], re.findall(r"\[\d+/(\d+)\]", x["log"])[-1:])
print(subprocess.run("sudo chroot rootfs /usr/bin/env CCACHE_DIR=/root/.ccache CCACHE_LOGFILE=/dev/null ccache -s -v; sudo grep -h -m3 'ccache' rootfs/root/.idf-mobile/projects/*/build/build.ninja rootfs/root/.idf-mobile/projects/*/build/CMakeFiles/rules.ninja", shell=True, capture_output=True, text=True).stdout)
for n in ("hello", "otro_proyecto"):
    r = subprocess.run(f"sudo grep -m1 -A6 '^build esp-idf/log/.*log_write.c.obj:\\|^build esp-idf/log/.*\\.c.obj:' rootfs/root/.idf-mobile/projects/{n}/build/build.ninja; sudo sh -c 'cat rootfs/root/.idf-mobile/projects/{n}/build/toolchain/cflags 2>/dev/null'", shell=True, capture_output=True, text=True).stdout
    print("FLAGS", n, r[:3000])
print("ccache: primer proyecto", st["elapsed_s"], "s; segundo proyecto distinto", s2["elapsed_s"], "s")
job, st = build("\nvoid rota(void) { esto_no_existe(); }\n")
assert st["status"] != "success" and st["errors"] and st["errors"][0]["line"], st
print("errores con archivo y línea OK:", st["errors"][0])
