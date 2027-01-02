#!/usr/bin/env python3
"""Pruebas rápidas del análisis de errores (sin ESP-IDF): python3 pruebas/test_errores.py"""
import io, pathlib, sys, unittest, zipfile
sys.path.insert(0, str(pathlib.Path(__file__).parent.parent / "imagen"))
from idf_build_server import ApiError, Builder, Job, read_zip

ROOT = pathlib.Path("/root/.idf-mobile/projects/blink")
IDF = "/root/esp/esp-idf/tools/cmake"
# Salida real de CMake: ESP-IDF envuelve la ejecución interna en otro error.
ANIDADO = f"""-- Building ESP-IDF components for target esp32s3
CMake Error at {IDF}/component.cmake:231 (message):
  CMake Warning at {IDF}/build.cmake:20 (message):

    aviso interno que no es la causa

  Call Stack (most recent call first):

    {ROOT}/main/CMakeLists.txt:3 (include)



  CMake Error at /usr/share/cmake-3.31/Modules/ExternalProject.cmake:1299
  (define_property):

    define_property command is not scriptable

  Call Stack (most recent call first):

    {IDF}/project.cmake:12 (include)
    {ROOT}/main/CMakeLists.txt:3 (include)
    {IDF}/scripts/component_get_requirements.cmake:9 (include)


Call Stack (most recent call first):
  {IDF}/build.cmake:660 (__component_get_requirements)
  CMakeLists.txt:5 (project)


-- Configuring incomplete, errors occurred!
"""


def analizar(texto):
    job = Job("blink", "esp32s3", {}, False)
    for line in texto.splitlines():
        job.write(line, ROOT)
    job.end_cmake(ROOT)
    return job


class Errores(unittest.TestCase):
    def test_error_anidado(self):
        self.assertEqual([(p["file"], p["line"], p["message"]) for p in analizar(ANIDADO).problems],
                         [("main/CMakeLists.txt", 3, "define_property command is not scriptable")])

    def test_error_simple_en_varias_lineas(self):
        p = analizar(f"""CMake Error at {IDF}/build.cmake:328 (message):
  Failed to resolve component 'sensor' required by component 'main': unknown
  name.
Call Stack (most recent call first):
  {IDF}/build.cmake:371 (__build_resolve_and_add_req)
  CMakeLists.txt:5 (project)


-- Configuring incomplete, errors occurred!
""").problems
        self.assertEqual(len(p), 1)
        self.assertEqual((p[0]["file"], p[0]["line"]), ("CMakeLists.txt", 5))
        self.assertTrue(p[0]["message"].endswith("'main': unknown name."))

    def test_aviso_suelto_no_es_error(self):
        self.assertEqual(analizar("CMake Warning at CMakeLists.txt:3 (message):\n  algo\n\n\n-- ok\n").problems, [])

    def test_error_que_solo_envuelve_un_aviso(self):
        p = analizar(f"CMake Error at {IDF}/component.cmake:231 (message):\n"
                     f"  CMake Warning at {IDF}/build.cmake:20 (message):\n\n    aviso\n\n\n"
                     "Call Stack (most recent call first):\n  CMakeLists.txt:5 (project)\n\n-- fin").problems
        self.assertEqual([(x["file"], x["line"]) for x in p], [("CMakeLists.txt", 5)])
        self.assertIn("no pudo configurar", p[0]["message"])

    def test_error_en_una_linea_y_al_final(self):
        p = analizar("CMake Error: The source directory does not exist.").problems
        self.assertEqual(p[0]["message"], "The source directory does not exist.")

    def test_error_externo_sin_cmake_interno(self):
        p = analizar(f"CMake Error at {IDF}/build.cmake:707 (message):\n  ERROR: no such component\n\n").problems
        self.assertEqual(p[0]["message"], "ERROR: no such component")

    def test_gcc_sigue_igual(self):
        p = analizar(f"{ROOT}/main/main.c:7:5: error: 'x' undeclared").problems
        self.assertEqual((p[0]["file"], p[0]["line"], p[0]["column"]), ("main/main.c", 7, 5))

    def test_cmakelists_cambiados(self):
        raiz = b"cmake_minimum_required(VERSION 3.16)\n\ninclude($ENV{IDF_PATH}/tools/cmake/project.cmake)\nproject(x)\n"
        comp = b'idf_component_register(SRCS "main.c")\n'
        job = Job("blink", "esp32s3", {"CMakeLists.txt": raiz, "main/CMakeLists.txt": raiz}, False)
        self.assertFalse(Builder.check_cmake(job))
        self.assertEqual((job.problems[0]["file"], job.problems[0]["line"]), ("main/CMakeLists.txt", 3))
        self.assertTrue(job.hint)
        self.assertFalse(Builder.check_cmake(Job("b", "esp32s3", {"CMakeLists.txt": comp}, False)))
        self.assertTrue(Builder.check_cmake(
            Job("b", "esp32s3", {"CMakeLists.txt": raiz, "main/CMakeLists.txt": comp}, False)))


class Zip(unittest.TestCase):
    def zip(self, *names):
        out = io.BytesIO()
        with zipfile.ZipFile(out, "w") as z:
            for n in names:
                z.writestr(n, "x")
        return out.getvalue()

    def test_nombres_ambiguos(self):
        self.assertIn("main/a.c", read_zip(self.zip("CMakeLists.txt", "main/a.c")))
        for malos in (["a.c", "A.c"], ["main", "main/a.c"], ["../a.c"], ["/a.c"]):
            with self.assertRaises(ApiError, msg=malos):
                read_zip(self.zip("CMakeLists.txt", *malos))


unittest.main()
