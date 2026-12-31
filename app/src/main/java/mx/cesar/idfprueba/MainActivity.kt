package mx.cesar.idfprueba

import android.Manifest
import android.app.Activity
import android.app.AlertDialog
import android.content.ClipData
import android.content.ClipboardManager
import android.content.Intent
import android.os.Build
import android.os.Bundle
import android.view.Gravity
import android.widget.Button
import android.widget.LinearLayout
import android.widget.ScrollView
import android.widget.TextView
import android.widget.Toast
import mx.cesar.idfprueba.Engine.State

class MainActivity : Activity() {
    private lateinit var status: TextView
    private lateinit var code: TextView
    private lateinit var log: TextView
    private lateinit var scroll: ScrollView
    private lateinit var power: Button
    private var pending = false

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        status = TextView(this).apply { textSize = 22f; gravity = Gravity.CENTER }
        code = TextView(this).apply { textSize = 48f; gravity = Gravity.CENTER; setTextIsSelectable(true) }
        log = TextView(this).apply { typeface = android.graphics.Typeface.MONOSPACE; textSize = 12f; setTextIsSelectable(true) }
        scroll = ScrollView(this).apply { addView(log) }
        val root = LinearLayout(this).apply {
            orientation = LinearLayout.VERTICAL
            setPadding(48, 48, 48, 32)
            fitsSystemWindows = true
        }
        fun button(text: String, action: () -> Unit) = Button(this).apply {
            this.text = text
            setOnClickListener { action() }
            root.addView(this)
        }
        root.addView(status)
        root.addView(code)
        power = button("") {
            val running = Engine.state != State.STOPPED && Engine.state != State.ERROR
            start(if (running) EngineService.STOP else null)
        }
        button("Abrir IDF Studio") {
            val intent = STUDIO.firstNotNullOfOrNull { packageManager.getLaunchIntentForPackage(it) }
            if (intent != null) startActivity(intent)
            else Toast.makeText(this, "IDF Studio no está instalada", Toast.LENGTH_SHORT).show()
        }
        button("Copiar registro") {
            getSystemService(ClipboardManager::class.java)
                .setPrimaryClip(ClipData.newPlainText("registro", "${Build.MODEL} API ${Build.VERSION.SDK_INT}\n${Engine.log()}"))
        }
        button("Licencias") { showLicenses() }
        root.addView(scroll, LinearLayout.LayoutParams(-1, 0, 1f))
        setContentView(root)
        if (Build.VERSION.SDK_INT >= 33) requestPermissions(arrayOf(Manifest.permission.POST_NOTIFICATIONS), 1)
    }

    private fun showLicenses() {
        // AVISOS.txt primero; después el texto de cada licencia.
        val names = assets.list("licencias").orEmpty().sortedBy { if (it == "AVISOS.txt") "" else it }
        val text = names.joinToString("\n\n") { name ->
            "===== $name =====\n" + assets.open("licencias/$name").bufferedReader().use { it.readText() }
        }
        val view = TextView(this).apply { this.text = text; textSize = 11f; setPadding(48, 24, 48, 24); setTextIsSelectable(true) }
        AlertDialog.Builder(this).setTitle("Licencias")
            .setView(ScrollView(this).apply { addView(view) })
            .setPositiveButton("Cerrar", null).show()
    }

    private fun start(action: String?) {
        startForegroundService(Intent(this, EngineService::class.java).setAction(action))
    }

    override fun onResume() {
        super.onResume()
        Engine.listener = {
            if (!pending) {
                pending = true
                log.postDelayed({ pending = false; render() }, 200)
            }
        }
        render()
    }

    override fun onPause() {
        Engine.listener = null
        pending = false
        super.onPause()
    }

    private fun render() {
        val state = Engine.state
        status.text = state.label
        code.text = Engine.code?.let { "Código: $it" } ?: ""
        power.text = when {
            state != State.STOPPED && state != State.ERROR -> "Apagar motor"
            Engine.installed(this) -> "Encender motor"
            else -> "Instalar y encender"
        }
        log.text = Engine.log()
        scroll.post { scroll.fullScroll(ScrollView.FOCUS_DOWN) }
    }

    private companion object {
        // Si está instalada la versión de prueba, se abre esa.
        val STUDIO = listOf("com.aistudio.idfstudio.kxmpqr.prueba", "com.aistudio.idfstudio.kxmpqr")
    }
}
