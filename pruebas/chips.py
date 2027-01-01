#!/usr/bin/env python3
"""Con el servidor encendido, instala los paquetes como lo hace la app y compila para cada chip."""
import io, json, pathlib, re, subprocess, sys, time, urllib.request, zipfile

log, project, rootfs = (pathlib.Path(a) for a in sys.argv[1:4])
base, token = "http://127.0.0.1:8765", None


def call(path, data=None):
    req = urllib.request.Request(base + path, data=data)
    if token:
        req.add_header("Authorization", "Bearer " + token)
    return json.loads(urllib.request.urlopen(req, timeout=60).read())


for _ in range(180):
    m = re.search(r"emparejar: (\d{3}) (\d{3})", log.read_text())
    if m:
        break
    time.sleep(1)
else:
    sys.exit("el servidor no arranco")
token = call("/pair", json.dumps({"code": m[1] + m[2]}).encode())["token"]
assert call("/health")["targets"] == ["esp32s3"]

props = dict(l.split("=", 1) for l in pathlib.Path("chips.properties").read_text().split())
expected = {"esp32s3"}
for pack in ("xtensa", "riscv"):
    subprocess.run(["sudo", "tar", "-xzf", props[pack + ".url"].rsplit("/", 1)[1], "-C", rootfs], check=True)
    subprocess.run(["sudo", "mkdir", "-p", rootfs / "root/.espressif/chips"], check=True)
    subprocess.run(["sudo", "tee", rootfs / f"root/.espressif/chips/{pack}.txt"], check=True, stdout=subprocess.DEVNULL,
                   input=(props[pack + ".targets"] + "\n" + props[pack + ".sha256"]).encode())
    expected |= set(props[pack + ".targets"].split(","))
    for _ in range(60):
        got = set(call("/health")["targets"])
        if got == expected:
            break
        time.sleep(2)
    assert got == expected, (got, expected)
    print("chips sin reiniciar:", sorted(got), flush=True)

failed = []
for target in sorted(expected):
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        for f in project.rglob("*"):
            if f.is_file():
                z.write(f, f.relative_to(project))
    job = call(f"/build?project=hola_{target}&target={target}", buf.getvalue())["job_id"]
    while not (st := call(f"/build/{job}?offset=0"))["log_complete"]:
        time.sleep(2)
    print(target, st["status"], st["elapsed_s"], "s", st["size"], flush=True)
    if st["status"] != "success":
        failed.append(target)
        print(st["log"][-3000:])
assert not failed, failed
