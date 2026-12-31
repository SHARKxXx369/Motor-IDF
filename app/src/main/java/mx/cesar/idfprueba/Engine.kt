package mx.cesar.idfprueba

import android.content.Context
import android.os.Build
import android.os.StatFs
import android.os.SystemClock
import java.io.File
import java.io.FileInputStream
import java.net.HttpURLConnection
import java.net.URL
import java.security.MessageDigest
import java.util.Properties

/** Estado y operaciones del motor: instalar el entorno y ejecutar procesos dentro de él. */
object Engine {
    enum class State(val label: String) {
        STOPPED("Apagado"), INSTALLING("Instalando entorno"), STARTING("Cargando ESP-IDF"),
        READY("Listo"), BUILDING("Compilando"), ERROR("Error (revisa el registro)")
    }

    @Volatile var state = State.STOPPED
        private set
    @Volatile var code: String? = null
        private set
    @Volatile var listener: (() -> Unit)? = null
    private val lines = ArrayDeque<String>()

    fun update(newState: State = state, newCode: String? = code) {
        state = newState
        code = newCode
        listener?.invoke()
    }

    fun say(line: String) {
        synchronized(lines) {
            lines.addLast(line)
            while (lines.size > 500) lines.removeFirst()
        }
        listener?.invoke()
    }

    fun log(): String = synchronized(lines) { lines.joinToString("\n") }

    fun rootfs(c: Context) = File(c.filesDir, "rootfs")
    private fun marker(c: Context) = File(c.filesDir, "rootfs.ok")
    private fun meta(c: Context) = Properties().apply { c.assets.open("rootfs.properties").use { load(it) } }
    fun installed(c: Context) = marker(c).let { it.exists() && it.readText() == meta(c).getProperty("sha256") }

    private fun builder(c: Context, cmd: List<String>): ProcessBuilder {
        val libDir = c.applicationInfo.nativeLibraryDir
        val tmp = File(c.cacheDir, "proot").apply { mkdirs() }
        return ProcessBuilder(cmd).redirectErrorStream(true).apply {
            environment()["LD_LIBRARY_PATH"] = libDir
            environment()["PROOT_LOADER"] = "$libDir/libproot-loader.so"
            environment()["PROOT_TMP_DIR"] = tmp.absolutePath
        }
    }

    /** Arranca un script de bash dentro del rootfs. */
    fun startInRootfs(c: Context, script: String): Process {
        val cmd = listOf(
            "${c.applicationInfo.nativeLibraryDir}/libproot.so", "--kill-on-exit", "--link2symlink", "-0",
            "-r", rootfs(c).absolutePath, "-b", "/dev", "-b", "/proc", "-b", "/sys", "-w", "/root"
        ) + fakeProc(c) + listOf(
            "/usr/bin/env", "-i", "HOME=/root", "TMPDIR=/tmp", "LANG=C.UTF-8",
            "PATH=/usr/sbin:/usr/bin:/sbin:/bin", "/bin/bash", "-c", script
        )
        return builder(c, cmd).start().also { it.outputStream.close() }
    }

    /**
     * Android oculta varios archivos de /proc a las apps (psutil, que usa ESP-IDF, necesita
     * /proc/stat). Como hace proot-distro, se monta un sustituto solo si el real no se puede leer.
     */
    private fun fakeProc(c: Context): List<String> {
        val dir = File(c.filesDir, "fakeproc").apply { mkdirs() }
        val uptime = SystemClock.elapsedRealtime() / 1000
        val boot = System.currentTimeMillis() / 1000 - uptime
        val stat = buildString {
            append("cpu  0 0 0 0 0 0 0 0 0 0\n")
            for (i in 0 until Runtime.getRuntime().availableProcessors()) append("cpu$i 0 0 0 0 0 0 0 0 0 0\n")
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

    private fun run(c: Context, vararg cmd: String) {
        val p = builder(c, cmd.toList()).start()
        p.inputStream.bufferedReader().forEachLine { say(it) }
        if (p.waitFor() != 0) throw IllegalStateException("falló ${cmd[0]}")
    }

    fun install(c: Context) {
        if (installed(c)) return
        if (Build.SUPPORTED_ABIS.firstOrNull() != "arm64-v8a") throw IllegalStateException("Se necesita ARM64")
        update(State.INSTALLING, null)
        val meta = meta(c)
        val sha = meta.getProperty("sha256")
        val size = meta.getProperty("size").toLong()
        val archive = File(c.filesDir, "rootfs.tar.gz")
        val need = meta.getProperty("unpacked").toLong() + size - archive.length()
        val free = StatFs(c.filesDir.absolutePath).availableBytes
        if (free < need) throw IllegalStateException("Faltan ${(need - free) / 1_000_000} MB libres")
        download(meta.getProperty("url"), archive, size)
        say("Verificando SHA-256…")
        val digest = MessageDigest.getInstance("SHA-256")
        FileInputStream(archive).use { input ->
            val buf = ByteArray(1 shl 16)
            while (true) { val n = input.read(buf); if (n < 0) break; digest.update(buf, 0, n) }
        }
        if (digest.digest().joinToString("") { "%02x".format(it) } != sha) {
            archive.delete()
            throw IllegalStateException("Descarga dañada; vuelve a intentar")
        }
        say("Descomprimiendo…")
        marker(c).delete()
        run(c, "/system/bin/rm", "-rf", rootfs(c).absolutePath) // no sigue enlaces fuera del rootfs
        rootfs(c).mkdirs()
        run(c, "/system/bin/tar", "-xzf", archive.absolutePath, "-C", rootfs(c).absolutePath)
        marker(c).writeText(sha)
        archive.delete()
        say("Entorno instalado.")
    }

    /** El servidor viaja en el APK: así una corrección no obliga a descargar el entorno de nuevo. */
    fun updateServer(c: Context) {
        val dest = File(rootfs(c), "opt/idf-server/idf_build_server.py")
        val tmp = File(dest.path + ".nuevo")
        c.assets.open("idf_build_server.py").use { input -> tmp.outputStream().use { input.copyTo(it) } }
        if (!tmp.renameTo(dest)) throw IllegalStateException("No se pudo actualizar el servidor")
    }

    private fun download(url: String, dest: File, size: Long) {
        if (dest.length() == size) return
        if (dest.length() > size) dest.delete()
        val have = dest.length()
        val conn = URL(url).openConnection() as HttpURLConnection
        conn.connectTimeout = 30_000
        conn.readTimeout = 60_000
        if (have > 0) conn.setRequestProperty("Range", "bytes=$have-")
        val status = conn.responseCode
        if (status != 200 && status != 206) throw IllegalStateException("descarga HTTP $status")
        var done = if (status == 206) have else 0L
        var last = -1L
        conn.inputStream.use { input ->
            java.io.FileOutputStream(dest, status == 206).use { out ->
                val buf = ByteArray(1 shl 16)
                while (true) {
                    val n = input.read(buf)
                    if (n < 0) break
                    out.write(buf, 0, n)
                    done += n
                    val step = done * 20 / size
                    if (step != last) { say("Descarga ${step * 5} % de ${size / 1_000_000} MB"); last = step }
                }
            }
        }
        if (dest.length() != size) throw IllegalStateException("Descarga incompleta; vuelve a encender para reanudar")
    }
}
