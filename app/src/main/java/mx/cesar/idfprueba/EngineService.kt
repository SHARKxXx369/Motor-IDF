package mx.cesar.idfprueba

import android.app.Notification
import android.app.NotificationChannel
import android.app.NotificationManager
import android.app.PendingIntent
import android.app.Service
import android.content.Intent
import android.os.IBinder
import android.os.PowerManager
import mx.cesar.idfprueba.Engine.State
import org.json.JSONObject
import java.io.File
import java.net.HttpURLConnection
import java.net.URL
import kotlin.concurrent.thread

/** Mantiene vivo el servidor de compilación en segundo plano. */
class EngineService : Service() {
    @Volatile private var process: Process? = null
    @Volatile private var stopping = false
    private var worker: Thread? = null
    private val wake by lazy {
        getSystemService(PowerManager::class.java).newWakeLock(PowerManager.PARTIAL_WAKE_LOCK, "idfmotor:build").apply { setReferenceCounted(false) }
    }
    private val home get() = File(Engine.rootfs(this), "root/.idf-mobile")

    override fun onBind(intent: Intent?): IBinder? = null

    override fun onStartCommand(intent: Intent?, flags: Int, startId: Int): Int {
        getSystemService(NotificationManager::class.java)
            .createNotificationChannel(NotificationChannel(CHANNEL, "Motor", NotificationManager.IMPORTANCE_LOW))
        startForeground(1, notification("Iniciando…"))
        if (intent?.action == STOP) {
            shutdown()
        } else if (worker?.isAlive != true) {
            stopping = false
            worker = thread { serve() }
        }
        return START_NOT_STICKY
    }

    private fun serve() {
        try {
            Engine.install(this)
            if (stopping) { Engine.update(State.STOPPED, null); return }
            killStaleServer()
            Engine.updateServer(this)
            Engine.update(State.STARTING, null)
            notify("Cargando ESP-IDF…")
            // $$ pasa a ser el PID de python (exec); proot no virtualiza los PID.
            val p = Engine.startInRootfs(
                this,
                "mkdir -p -m 700 /root/.idf-mobile && echo \$\$ > /root/.idf-mobile/pid && " +
                    "exec python3 -u /opt/idf-server/idf_build_server.py --jobs 4"
            )
            process = p
            // "Detener" pudo llegar mientras arrancaba proot.
            if (stopping) p.destroy()
            thread { watch(p) }
            val codeLine = Regex("Codigo para emparejar: (\\d{3} \\d{3})")
            p.inputStream.bufferedReader().forEachLine { line ->
                Engine.say(line)
                codeLine.find(line)?.let {
                    Engine.update(State.READY, it.groupValues[1])
                    notify("Listo · código ${it.groupValues[1]}")
                }
            }
            val exit = p.waitFor()
            if (!stopping) Engine.say("El servidor terminó (código $exit). Si usas Termux, cierra ahí idf-server.")
            Engine.update(if (stopping) State.STOPPED else State.ERROR, null)
        } catch (e: Exception) {
            Engine.say("Error: ${e.message}")
            Engine.update(State.ERROR, null)
        } finally {
            process = null
            stopForeground(STOP_FOREGROUND_REMOVE)
            stopSelf()
        }
    }

    /** Consulta /health para saber si compila y mantener la CPU despierta solo entonces. */
    private fun watch(p: Process) {
        while (p.isAlive) {
            Thread.sleep(3000)
            if (Engine.state != State.READY && Engine.state != State.BUILDING) continue
            val busy = try {
                val token = File(home, "token").readText().trim()
                val conn = URL("http://127.0.0.1:8765/health").openConnection() as HttpURLConnection
                conn.connectTimeout = 2000
                conn.readTimeout = 2000
                conn.setRequestProperty("Authorization", "Bearer $token")
                JSONObject(conn.inputStream.bufferedReader().readText()).optBoolean("busy")
            } catch (e: Exception) {
                continue
            }
            // Se renueva en cada consulta: una compilación larga no pierde el wakelock.
            if (busy) wake.acquire(10 * 60 * 1000L)
            if (busy && Engine.state == State.READY) {
                Engine.update(State.BUILDING)
                notify("Compilando…")
            } else if (!busy && Engine.state == State.BUILDING) {
                if (wake.isHeld) wake.release()
                Engine.update(State.READY)
                notify("Listo")
            }
        }
        if (wake.isHeld) wake.release()
    }

    private fun signalServer(pid: Int) {
        val cmdline = try { File("/proc/$pid/cmdline").readText() } catch (e: Exception) { return }
        // Solo si ese PID sigue siendo nuestro servidor.
        if ("idf_build_server" in cmdline) android.os.Process.sendSignal(pid, 15)
    }

    private fun savedPid(): Int? = try { File(home, "pid").readText().trim().toInt() } catch (e: Exception) { null }

    private fun killStaleServer() {
        savedPid()?.let { signalServer(it); Thread.sleep(800) }
    }

    private fun shutdown() {
        stopping = true
        val p = process
        if (p == null) {
            Engine.update(State.STOPPED, null)
            stopForeground(STOP_FOREGROUND_REMOVE)
            stopSelf()
            return
        }
        thread {
            savedPid()?.let { signalServer(it) }
            Thread.sleep(3000)
            if (p.isAlive) p.destroy()
        }
    }

    override fun onDestroy() {
        stopping = true
        savedPid()?.let { signalServer(it) }
        process?.destroy()
        super.onDestroy()
    }

    private fun notification(text: String): Notification =
        Notification.Builder(this, CHANNEL)
            .setContentTitle("IDF Motor")
            .setContentText(text)
            .setSmallIcon(android.R.drawable.stat_sys_download_done)
            .setContentIntent(
                PendingIntent.getActivity(this, 0, Intent(this, MainActivity::class.java), PendingIntent.FLAG_IMMUTABLE)
            )
            .setOngoing(true)
            .build()

    private fun notify(text: String) =
        getSystemService(NotificationManager::class.java).notify(1, notification(text))

    companion object {
        const val STOP = "stop"
        private const val CHANNEL = "engine"
    }
}
