package mx.cesar.idfprueba

import android.app.Notification
import android.app.NotificationChannel
import android.app.NotificationManager
import android.app.Service
import android.content.Intent
import android.os.IBinder
import android.os.PowerManager

/** Servicio en primer plano + wake lock mientras se compila. */
class KeepAlive : Service() {
    private var lock: PowerManager.WakeLock? = null

    override fun onCreate() {
        super.onCreate()
        getSystemService(NotificationManager::class.java)
            .createNotificationChannel(NotificationChannel("build", "Compilación", NotificationManager.IMPORTANCE_LOW))
        startForeground(
            1,
            Notification.Builder(this, "build")
                .setContentTitle("IDF Prueba")
                .setContentText("Compilando…")
                .setSmallIcon(android.R.drawable.stat_sys_download)
                .build()
        )
        lock = getSystemService(PowerManager::class.java)
            .newWakeLock(PowerManager.PARTIAL_WAKE_LOCK, "idfprueba:build")
            .apply { acquire(60 * 60 * 1000L) }
    }

    override fun onDestroy() {
        lock?.let { if (it.isHeld) it.release() }
        super.onDestroy()
    }

    override fun onBind(intent: Intent?): IBinder? = null
}
