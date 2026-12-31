import json, sys
OPCIONALES = {"xtensa-esp-elf-gdb", "riscv32-esp-elf-gdb", "riscv32-esp-elf", "openocd-esp32", "esp32ulp-elf"}
path = sys.argv[1]
data = json.load(open(path))
for tool in data["tools"]:
    if tool["name"] in OPCIONALES:
        tool["install"] = "on_request"
        for override in tool.get("platform_overrides", []):
            override.pop("install", None)
json.dump(data, open(path, "w"), indent=2)
