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


def build(extra="", replace={}, project=project, name="hello"):
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        for f in project.rglob("*"):
            if f.is_file():
                rel = str(f.relative_to(project))
                text = replace[rel].encode() if rel in replace else f.read_bytes() + (extra.encode() if f.name == "hello_world_main.c" else b"")
                z.writestr(rel, text)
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
job, st = build("\nvoid rota(void) { esto_no_existe(); }\n")
assert st["status"] != "success" and st["errors"] and st["errors"][0]["line"], st
print("errores con archivo y línea OK:", st["errors"][0])
# CMakeLists.txt de la raíz pegado en main: se detecta sin esperar a CMake.
root_cmake = (project / "CMakeLists.txt").read_text()
job, st = build(replace={"main/CMakeLists.txt": root_cmake})
assert st["errors"][0]["file"] == "main/CMakeLists.txt" and st["hint"], st
print("CMakeLists cambiados OK:", st["elapsed_s"], "s", st["errors"][0])
# Mismo fallo interno de ESP-IDF, escrito de forma que solo CMake lo ve.
job, st = build(replace={"main/CMakeLists.txt": "set(p project)\ninclude($ENV{IDF_PATH}/tools/cmake/${p}.cmake)\n"})
print(st["log"][-2500:])
assert st["errors"][0]["file"] == "main/CMakeLists.txt", st["errors"]
assert "not scriptable" in st["errors"][0]["message"], st["errors"]
print("error interno de CMake OK:", st["errors"][0])
job, st = build(replace={"main/CMakeLists.txt": 'idf_component_register(SRCS "hello_world_main.c" REQUIRES no_existe)\n'})
assert "no_existe" in st["errors"][0]["message"], st["errors"]
print("componente inexistente OK:", st["errors"][0])
# Plantillas de IDF Studio, si se pasan: todas deben compilar tal como las crea la app.
failed = []
for tpl in sorted(pathlib.Path(sys.argv[3]).iterdir()) if len(sys.argv) > 3 else []:
    job, st = build(project=tpl, name=tpl.name)
    print("plantilla", tpl.name, st["status"], st["elapsed_s"], "s", st["progress"], st["size"], st["errors"][:3])
    if st["status"] != "success":
        failed.append(tpl.name)
        print(st["log"][-3000:])
assert not failed, failed
