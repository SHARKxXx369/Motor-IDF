package mx.cesar.idfprueba

import android.app.Activity
import android.content.ClipData
import android.content.ClipboardManager
import android.content.Intent
import android.os.Build
import android.os.Bundle
import android.os.StatFs
import android.os.SystemClock
import android.view.WindowManager
import android.widget.Button
import android.widget.LinearLayout
import android.widget.ScrollView
import android.widget.TextView
import java.io.File
import java.io.FileInputStream
import java.net.HttpURLConnection
import java.net.URL
import java.security.MessageDigest
import java.util.Properties
import kotlin.concurrent.thread

class MainActivity : Activity() {
    private lateinit var log: TextView
    private lateinit var scroll: ScrollView
    private val buttons = mutableListOf<Button>()
    private val lines = ArrayDeque<String>()
    private var noSeccomp = false

    private val libDir get() = applicationInfo.nativeLibraryDir
    private val rootfs get() = File(filesDir, "rootfs")
    private val marker get() = File(filesDir, "rootfs.ok")
    private val meta by lazy { Properties().apply { assets.open("rootfs.properties").use { load(it) } } }

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        window.addFlags(WindowManager.LayoutParams.FLAG_KEEP_SCREEN_ON)
        log = TextView(this).apply {
            typeface = android.graphics.Typeface.MONOSPACE
            textSize = 13f
            setTextIsSelectable(true)
        }
        scroll = ScrollView(this).apply { addView(log) }
        val root = LinearLayout(this).apply {
            orientation = LinearLayout.VERTICAL
            setPadding(32, 32, 32, 32)
            fitsSystemWindows = true
        }
        fun button(text: String, action: () -> Unit) {
            val b = Button(this).apply { this.text = text; setOnClickListener { run(action) } }
            buttons += b
            root.addView(b)
        }
        button("1. Preparar y probar") { basicTest() }
        button("2. Prueba de carga (400 compilaciones)") { loadTest() }
        button("3. Compilar proyecto ESP-IDF real") { keptAlive { projectTest() } }
        root.addView(Button(this).apply {
            text = "Copiar log"
            setOnClickListener {
                getSystemService(ClipboardManager::class.java)
                    .setPrimaryClip(ClipData.newPlainText("log", lines.joinToString("\n")))
            }
        })
        root.addView(scroll, LinearLayout.LayoutParams(-1, 0, 1f))
        setContentView(root)
        say("${Build.MODEL} · Android ${Build.VERSION.RELEASE} (API ${Build.VERSION.SDK_INT}) · targetSdk ${applicationInfo.targetSdkVersion}")
    }

    private fun say(s: String) = runOnUiThread {
        lines.addLast(s)
        while (lines.size > 600) lines.removeFirst()
        log.text = lines.joinToString("\n")
        scroll.post { scroll.fullScroll(ScrollView.FOCUS_DOWN) }
    }

    private fun run(action: () -> Unit) {
        buttons.forEach { it.isEnabled = false }
        thread {
            try {
                action()
            } catch (e: Exception) {
                say("FALLO: ${e.javaClass.simpleName}: ${e.message}")
            } finally {
                runOnUiThread { buttons.forEach { it.isEnabled = true } }
            }
        }
    }

    /** Ejecuta un proceso, vuelca su salida al log y devuelve el código de salida. */
    private fun exec(cmd: List<String>): Int {
        val pb = ProcessBuilder(cmd).redirectErrorStream(true)
        val tmp = File(cacheDir, "proot").apply { mkdirs() }
        pb.environment().apply {
            put("LD_LIBRARY_PATH", libDir)
            put("PROOT_LOADER", "$libDir/libproot-loader.so")
            put("PROOT_TMP_DIR", tmp.absolutePath)
            if (noSeccomp) put("PROOT_NO_SECCOMP", "1")
        }
        val p = pb.start()
        p.outputStream.close()
        p.inputStream.bufferedReader().forEachLine { say(it) }
        return p.waitFor()
    }

    /**
     * Android oculta varios archivos de /proc a las apps (psutil, que usa ESP-IDF, necesita
     * /proc/stat). Como hace proot-distro, se monta un sustituto solo si el real no se puede leer.
     */
    private fun fakeProc(): List<String> {
        val dir = File(filesDir, "fakeproc").apply { mkdirs() }
        val uptime = SystemClock.elapsedRealtime() / 1000
        val boot = System.currentTimeMillis() / 1000 - uptime
        val cpus = Runtime.getRuntime().availableProcessors()
        val stat = buildString {
            append("cpu  0 0 0 0 0 0 0 0 0 0\n")
            for (i in 0 until cpus) append("cpu$i 0 0 0 0 0 0 0 0 0 0\n")
            append("intr 0\nctxt 0\nbtime $boot\nprocesses 1\nprocs_running 1\nprocs_blocked 0\n")
        }
        val files = mapOf(
            "stat" to stat,
            "uptime" to "$uptime.00 0.00\n",
            "loadavg" to "0.00 0.00 0.00 1/100 1\n",
            "vmstat" to "nr_free_pages 0\npswpin 0\npswpout 0\n",
        )
        return files.flatMap { (name, content) ->
            val readable = try { FileInputStream("/proc/$name").use { it.read() }; true } catch (e: Exception) { false }
            if (readable) emptyList() else {
                val f = File(dir, name).apply { writeText(content) }
                listOf("-b", "${f.absolutePath}:/proc/$name")
            }
        }
    }

    private fun inRootfs(script: String): Int = exec(
        listOf(
            "$libDir/libproot.so", "--kill-on-exit", "--link2symlink", "-0",
            "-r", rootfs.absolutePath, "-b", "/dev", "-b", "/proc", "-b", "/sys", "-w", "/root"
        ) + fakeProc() + listOf(
            "/usr/bin/env", "-i", "HOME=/root", "TMPDIR=/tmp", "LANG=C.UTF-8",
            "PATH=/usr/sbin:/usr/bin:/sbin:/bin",
            "/bin/bash", "-c", script
        )
    )

    private fun check(name: String, code: Int) {
        say(if (code == 0) "PASS  $name" else "FALLO $name (código $code)")
        if (code != 0) throw IllegalStateException("se detuvo en: $name")
    }

    private fun basicTest() {
        say("\n--- Paso 1: proot desde el APK ---")
        check("proot se ejecuta", exec(listOf("$libDir/libproot.so", "--version")))

        say("\n--- Paso 2: entorno ---")
        prepareRootfs()

        say("\n--- Paso 3: Linux dentro de la app ---")
        val script = "uname -m && cat /etc/debian_version"
        noSeccomp = false
        var code = inRootfs(script)
        if (code != 0) {
            say("Reintento con PROOT_NO_SECCOMP=1")
            noSeccomp = true
            code = inRootfs(script)
        }
        check("Debian arranca (no_seccomp=$noSeccomp)", code)

        say("\n--- Paso 4: compilador descargado ---")
        check("gcc --version", inRootfs("exec bash -c '. /root/esp/esp-idf/export.sh >/dev/null 2>&1 && xtensa-esp32s3-elf-gcc --version'"))

        say("\n--- Paso 5: compilar C para ESP32-S3 ---")
        check(
            "compilación",
            inRootfs(
                ". /root/esp/esp-idf/export.sh >/dev/null 2>&1 && cd /tmp && printf 'int suma(int a,int b){return a+b;}\\n' > h.c && " +
                    "xtensa-esp32s3-elf-gcc -O2 -c h.c -o h.o && xtensa-esp32s3-elf-size h.o"
            )
        )
        say("\nTODO PASS. Toma captura y sigue con la prueba 2.")
    }

    private fun loadTest() {
        if (!marker.exists()) { say("Primero corre la prueba 1."); return }
        say("\n--- Prueba de carga: 4 compilaciones en paralelo ---")
        val start = System.currentTimeMillis()
        val code = inRootfs(
            ". /root/esp/esp-idf/export.sh >/dev/null 2>&1 && rm -rf /tmp/carga && mkdir -p /tmp/carga && cd /tmp/carga && " +
                "for i in \$(seq 1 150); do echo \"int f\$i(int *p,int n){int s=0;for(int k=0;k<n;k++)s+=p[k]*\$i+(k^\$i);return s;}\"; done > f.c && " +
                "seq 1 400 | xargs -P4 -I{} sh -c 'xtensa-esp32s3-elf-gcc -O2 -c f.c -o o{}.o && { [ \$(({} % 25)) -ne 0 ] || echo compilados {}; }' && " +
                "echo objetos: \$(ls o*.o | wc -l)"
        )
        say("Tiempo: ${(System.currentTimeMillis() - start) / 1000} s")
        say(if (code == 0) "PASS  carga completa" else "FALLO carga (código $code; 137 o 9 = Android mató procesos)")
    }

    /** Mantiene vivo el proceso (servicio en primer plano) para poder cambiar de app. */
    private fun keptAlive(action: () -> Unit) {
        val service = Intent(this, KeepAlive::class.java)
        runOnUiThread { startForegroundService(service) }
        try {
            action()
        } finally {
            runOnUiThread { stopService(service) }
        }
    }

    private fun projectTest() {
        if (!marker.exists() || marker.readText() != meta.getProperty("sha256")) {
            say("Primero corre la prueba 1."); return
        }
        say("\n--- Proyecto real: hello_world, 4 trabajos. Cámbiate a otra app. ---")
        val idf = ". /root/esp/esp-idf/export.sh >/dev/null 2>&1 && "
        fun step(name: String, script: String) {
            val start = System.currentTimeMillis()
            val code = inRootfs("exec bash -c '$idf$script'")
            say("$name: ${(System.currentTimeMillis() - start) / 1000} s")
            check(name, code)
        }
        step(
            "configurar",
            "rm -rf /root/hello && cp -r /root/esp/esp-idf/examples/get-started/hello_world /root/hello && " +
                "cd /root/hello && idf.py set-target esp32s3"
        )
        step("compilación completa", "cd /root/hello && ninja -C build -j4")
        step("recompilación tras un cambio", "cd /root/hello && touch main/*.c && ninja -C build -j4")
        step("binario", "ls -l /root/hello/build/hello_world.bin")
        say("\nPROYECTO REAL PASS")
    }

    private fun prepareRootfs() {
        val sha = meta.getProperty("sha256")
        if (marker.exists() && marker.readText() == sha) { say("Entorno ya instalado."); return }
        val need = meta.getProperty("unpacked").toLong() + meta.getProperty("size").toLong()
        val free = StatFs(filesDir.absolutePath).availableBytes
        say("Espacio libre ${free / 1_000_000} MB, necesario ${need / 1_000_000} MB")
        check("espacio", if (free > need) 0 else 1)

        val archive = File(filesDir, "rootfs.tar.gz")
        download(meta.getProperty("url"), archive, meta.getProperty("size").toLong())
        say("Verificando SHA-256…")
        val digest = MessageDigest.getInstance("SHA-256")
        FileInputStream(archive).use { input ->
            val buf = ByteArray(1 shl 16)
            while (true) { val n = input.read(buf); if (n < 0) break; digest.update(buf, 0, n) }
        }
        val got = digest.digest().joinToString("") { "%02x".format(it) }
        if (got != sha) { archive.delete(); throw IllegalStateException("SHA-256 distinto; vuelve a intentar") }

        say("Descomprimiendo (puede tardar un par de minutos)…")
        marker.delete()
        // rm del sistema: no sigue enlaces simbólicos fuera del rootfs.
        exec(listOf("/system/bin/rm", "-rf", rootfs.absolutePath))
        rootfs.mkdirs()
        check("descompresión", exec(listOf("/system/bin/tar", "-xzf", archive.absolutePath, "-C", rootfs.absolutePath)))
        marker.writeText(sha)
        archive.delete()
    }

    private fun download(url: String, dest: File, size: Long) {
        if (dest.length() == size) return
        if (dest.length() > size) dest.delete()
        val have = dest.length()
        val conn = URL(url).openConnection() as HttpURLConnection
        conn.connectTimeout = 30_000
        conn.readTimeout = 60_000
        if (have > 0) conn.setRequestProperty("Range", "bytes=$have-")
        val code = conn.responseCode
        if (code != 200 && code != 206) throw IllegalStateException("descarga HTTP $code")
        val append = code == 206
        var done = if (append) have else 0L
        var lastPercent = -1L
        conn.inputStream.use { input ->
            java.io.FileOutputStream(dest, append).use { out ->
                val buf = ByteArray(1 shl 16)
                while (true) {
                    val n = input.read(buf)
                    if (n < 0) break
                    out.write(buf, 0, n)
                    done += n
                    val percent = done * 100 / size
                    if (percent / 5 != lastPercent / 5) { say("Descarga $percent % de ${size / 1_000_000} MB"); lastPercent = percent }
                }
            }
        }
        if (dest.length() != size) throw IllegalStateException("descarga incompleta; toca el botón para reanudar")
    }
}
