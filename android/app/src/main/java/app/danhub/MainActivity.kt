package app.danhub

import android.Manifest
import android.app.Activity
import android.app.AlertDialog
import android.content.Intent
import android.content.pm.PackageManager
import android.graphics.Typeface
import android.net.Uri
import android.os.Build
import android.os.Bundle
import android.os.PowerManager
import android.provider.Settings
import android.text.InputType
import android.view.Gravity
import android.widget.EditText
import android.widget.ImageView
import android.widget.LinearLayout
import android.widget.TextView
import java.text.SimpleDateFormat
import java.util.Date
import java.util.Locale
import kotlin.concurrent.thread

class MainActivity : Activity() {
    private lateinit var prefs: Prefs
    private var discovery: Discovery? = null
    private var pairing: Pairing? = null
    private var statusView: TextView? = null
    private val agentListener = { render() }

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        prefs = Prefs(this)
        AgentService.channels(this)
        if (Build.VERSION.SDK_INT >= 33 &&
            checkSelfPermission(Manifest.permission.POST_NOTIFICATIONS) != PackageManager.PERMISSION_GRANTED
        ) {
            requestPermissions(arrayOf(Manifest.permission.POST_NOTIFICATIONS), 1)
        }
    }

    override fun onResume() {
        super.onResume()
        AgentState.listen(agentListener)
        if (prefs.paired && prefs.agentEnabled) AgentService.start(this)
        render()
        if (prefs.hasHub) checkUpdate(intent?.getBooleanExtra("update", false) == true)
    }

    override fun onPause() {
        AgentState.unlisten(agentListener)
        discovery?.stop()
        discovery = null
        super.onPause()
    }

    override fun onNewIntent(intent: Intent) {
        super.onNewIntent(intent)
        setIntent(intent)
    }

    private fun render() {
        if (pairing != null) return
        if (!prefs.hasHub) setupScreen() else homeScreen()
    }

    private fun header(col: LinearLayout) {
        val row = LinearLayout(this).apply { orientation = LinearLayout.HORIZONTAL; gravity = Gravity.CENTER_VERTICAL }
        row.addView(ImageView(this).apply { setImageResource(R.mipmap.ic_launcher) },
            LinearLayout.LayoutParams(Ui.dp(this, 52), Ui.dp(this, 52)))
        val t = LinearLayout(this).apply { orientation = LinearLayout.VERTICAL; setPadding(Ui.dp(this@MainActivity, 12), 0, 0, 0) }
        t.addView(Ui.title(this, "Dan Hub", 26f))
        t.addView(Ui.text(this, "casa digital", Ui.MUTED, 12f).apply { letterSpacing = 0.2f })
        row.addView(t)
        col.addView(row)
    }

    // ------------------------------------------------------------------ 1) encontrar o Hub
    private fun setupScreen() {
        val col = Ui.page(this)
        header(col)
        col.addView(Ui.text(this, "Vamos conectar este aparelho ao Dan Hub da sua casa. " +
            "O computador com o Dan Hub precisa estar ligado e no mesmo Wi‑Fi.", Ui.TEXT))
        val searching = Ui.text(this, "Procurando o Dan Hub na rede…")
        col.addView(searching)
        val found = LinearLayout(this).apply { orientation = LinearLayout.VERTICAL }
        col.addView(found)

        val card = Ui.card(this)
        card.addView(Ui.text(this, "Ou digite o endereço exibido no Dan Hub (ex.: 192.168.0.10):"))
        val input = EditText(this).apply {
            hint = "192.168.0.10"
            setTextColor(Ui.TEXT)
            setHintTextColor(Ui.MUTED)
            inputType = InputType.TYPE_CLASS_TEXT or InputType.TYPE_TEXT_VARIATION_URI
            background = Ui.rounded(this@MainActivity, Ui.BG, Ui.LINE, 10)
            val p = Ui.dp(this@MainActivity, 12)
            setPadding(p, p, p, p)
        }
        card.addView(input)
        card.addView(Ui.button(this, "Conectar", true) { tryHub(normalize(input.text.toString())) })
        col.addView(card)

        discovery?.stop()
        discovery = Discovery(this) { url ->
            searching.text = "Encontrado na rede:"
            found.addView(Ui.button(this, "Dan Hub — ${url.removePrefix("https://")}", true) { tryHub(url) })
        }.also { it.start() }
    }

    private fun normalize(raw: String): String {
        var s = raw.trim().trimEnd('/')
        if (s.isEmpty()) return s
        if (!s.startsWith("http")) s = "https://$s"
        s = s.replaceFirst("http://", "https://")
        val hostPart = s.removePrefix("https://")
        if (!hostPart.contains(":")) s = "$s:8443"
        return s
    }

    private fun tryHub(url: String) {
        if (url.isEmpty()) return
        val wait = AlertDialog.Builder(this, android.R.style.Theme_DeviceDefault_Dialog_Alert)
            .setMessage("Conectando a $url…").setCancelable(false).show()
        thread {
            val result = runCatching { Net.probeFingerprint(url) }
            runOnUiThread {
                wait.dismiss()
                result.onSuccess { fp -> confirmFingerprint(url, fp) }
                result.onFailure { e ->
                    alert("Não foi possível conectar",
                        "${e.message}\n\nConfira se o Dan Hub está aberto no computador, se o endereço está certo " +
                            "e se o Windows liberou o acesso na rede (rede Privada).")
                }
            }
        }
    }

    private fun confirmFingerprint(url: String, fp: String) {
        val msg = TextView(this).apply {
            text = "Para sua segurança, confira se este código é igual ao exibido no Dan Hub " +
                "(Configurações → Segurança → Impressão digital):\n\n$fp"
            setTextColor(Ui.TEXT)
            textSize = 15f
            typeface = Typeface.MONOSPACE
            val p = Ui.dp(this@MainActivity, 20)
            setPadding(p, p, p, 0)
        }
        AlertDialog.Builder(this, android.R.style.Theme_DeviceDefault_Dialog_Alert)
            .setTitle("Este é o seu Dan Hub?").setView(msg)
            .setPositiveButton("Confere") { _, _ ->
                prefs.hubUrl = url
                prefs.fingerprint = fp
                discovery?.stop()
                render()
                askAgent()
            }
            .setNegativeButton("Cancelar", null).show()
    }

    private fun askAgent() {
        AlertDialog.Builder(this, android.R.style.Theme_DeviceDefault_Dialog_Alert)
            .setTitle("Controlar este aparelho?")
            .setMessage("Permite que o Dan Hub envie arquivos e vídeos para este aparelho, ajuste o volume, " +
                "controle a reprodução e veja a bateria. Você pode desligar isso quando quiser.")
            .setPositiveButton("Permitir") { _, _ -> startPairing() }
            .setNegativeButton("Agora não", null).show()
    }

    // ------------------------------------------------------------------ 2) tela principal
    private fun homeScreen() {
        val col = Ui.page(this)
        header(col)
        col.addView(Ui.text(this, "Conectado a ${prefs.hubUrl?.removePrefix("https://")}", Ui.MUTED, 13f))

        col.addView(Ui.button(this, "Abrir painel do Dan Hub", true) {
            startActivity(Intent(this, PanelActivity::class.java))
        })

        val dev = Ui.card(this)
        dev.addView(Ui.title(this, "Este aparelho", 18f))
        statusView = Ui.text(this, "", if (AgentState.connected) Ui.OK else Ui.MUTED)
        when {
            !prefs.paired -> {
                statusView!!.text = "Ainda não pode ser controlado pelo Dan Hub."
                dev.addView(statusView)
                dev.addView(Ui.button(this, "Permitir que o Dan Hub controle este aparelho") { startPairing() })
            }
            !prefs.agentEnabled -> {
                statusView!!.text = "Controle desativado."
                dev.addView(statusView)
                dev.addView(Ui.button(this, "Reativar") { prefs.agentEnabled = true; AgentService.start(this); render() })
            }
            else -> {
                statusView!!.text = "● " + AgentState.status
                dev.addView(statusView)
                dev.addView(Ui.button(this, "Desativar controle") {
                    prefs.agentEnabled = false; AgentService.stop(this); render()
                })
            }
        }
        col.addView(dev)

        if (prefs.paired && prefs.agentEnabled) permissionsCard(col)

        col.addView(Ui.button(this, "Arquivos recebidos") { showReceived() })
        col.addView(Ui.button(this, "Procurar atualização do app") { checkUpdate(true, manual = true) })
        col.addView(Ui.button(this, "Trocar de Dan Hub / desconectar") {
            AlertDialog.Builder(this, android.R.style.Theme_DeviceDefault_Dialog_Alert)
                .setMessage("Desconectar este aparelho do Dan Hub?")
                .setPositiveButton("Desconectar") { _, _ ->
                    AgentService.stop(this); prefs.forgetHub(); render()
                }.setNegativeButton("Cancelar", null).show()
        })
        col.addView(Ui.spacer(this, 16))
        col.addView(Ui.text(this, "Versão ${BuildConfig.VERSION_NAME}", Ui.MUTED, 12f))
    }

    private fun permissionsCard(col: LinearLayout) {
        val needOverlay = Build.VERSION.SDK_INT >= 29 && !Settings.canDrawOverlays(this)
        val pm = getSystemService(POWER_SERVICE) as PowerManager
        val needBattery = Build.VERSION.SDK_INT >= 23 && !pm.isIgnoringBatteryOptimizations(packageName)
        if (!needOverlay && !needBattery) return
        val card = Ui.card(this)
        card.addView(Ui.title(this, "Recomendado", 16f, Ui.WARN))
        if (needOverlay) {
            card.addView(Ui.text(this, "Para abrir vídeos e fotos enviados pelo Hub automaticamente na tela, " +
                "permita \"Sobrepor a outros apps\"."))
            card.addView(Ui.button(this, "Permitir abrir mídia automaticamente") {
                runCatching {
                    startActivity(Intent(Settings.ACTION_MANAGE_OVERLAY_PERMISSION, Uri.parse("package:$packageName")))
                }
            })
        }
        if (needBattery) {
            card.addView(Ui.text(this, "Para o Dan Hub continuar conectado em segundo plano, deixe-o fora da economia de bateria."))
            card.addView(Ui.button(this, "Manter conectado") {
                runCatching {
                    @Suppress("BatteryLife")
                    startActivity(Intent(Settings.ACTION_REQUEST_IGNORE_BATTERY_OPTIMIZATIONS, Uri.parse("package:$packageName")))
                }
            })
        }
        col.addView(card)
    }

    // ------------------------------------------------------------------ pareamento
    private fun startPairing() {
        val col = Ui.page(this)
        header(col)
        col.addView(Ui.title(this, "Autorize no Dan Hub", 20f))
        col.addView(Ui.text(this, "No computador, abra o Dan Hub → Configurações → Agentes e digite este código:", Ui.TEXT))
        val code = TextView(this).apply {
            text = "…"
            textSize = 54f
            typeface = Typeface.create(Typeface.MONOSPACE, Typeface.BOLD)
            setTextColor(Ui.ACCENT)
            gravity = Gravity.CENTER
            setPadding(0, Ui.dp(this@MainActivity, 24), 0, Ui.dp(this@MainActivity, 24))
        }
        col.addView(code)
        val info = Ui.text(this, "Aguardando aprovação (até 10 minutos)…")
        col.addView(info)
        col.addView(Ui.button(this, "Cancelar") { pairing?.cancel(); pairing = null; render() })
        pairing = Pairing(this, { c -> code.text = c.substring(0, 3) + " " + c.substring(3) }) { ok, err ->
            pairing = null
            if (ok) {
                AgentService.start(this)
                alert("Pronto!", "Este aparelho agora aparece no Dan Hub e pode receber arquivos e comandos.")
            } else {
                alert("Não foi possível parear", err ?: "")
            }
            render()
        }.also { it.start() }
    }

    // ------------------------------------------------------------------ arquivos recebidos
    private fun showReceived() {
        val items = FileStore(this).list()
        if (items.isEmpty()) {
            alert("Arquivos recebidos", "Nada por aqui ainda. Envie arquivos pelo Dan Share no computador.")
            return
        }
        val fmt = SimpleDateFormat("dd/MM HH:mm", Locale("pt", "BR"))
        val labels = items.map { "${it.name}  ·  ${fmt.format(Date(it.modified))}" }.toTypedArray()
        AlertDialog.Builder(this, android.R.style.Theme_DeviceDefault_Dialog_Alert)
            .setTitle("Arquivos recebidos")
            .setItems(labels) { _, i ->
                startActivity(Intent(this, PlayerActivity::class.java).setData(items[i].uri).putExtra("name", items[i].name))
            }.setNegativeButton("Fechar", null).show()
    }

    // ------------------------------------------------------------------ atualização
    private fun checkUpdate(prompt: Boolean, manual: Boolean = false) {
        val now = System.currentTimeMillis()
        if (!prompt && now - prefs.lastUpdateCheck < 6 * 3600 * 1000L) return
        prefs.lastUpdateCheck = now
        thread {
            val info = Updater.available(this)
            runOnUiThread {
                if (isFinishing) return@runOnUiThread
                if (info == null) {
                    if (manual) alert("Atualização", "Você já está na versão mais recente que o Dan Hub oferece.")
                    return@runOnUiThread
                }
                AlertDialog.Builder(this, android.R.style.Theme_DeviceDefault_Dialog_Alert)
                    .setTitle("Nova versão ${info.version}")
                    .setMessage("Uma atualização do app está disponível no seu Dan Hub. Instalar agora?")
                    .setPositiveButton("Atualizar") { _, _ -> doUpdate(info) }
                    .setNegativeButton("Depois", null).show()
            }
        }
    }

    private fun doUpdate(info: Updater.Info) {
        if (!Updater.ensurePermission(this)) {
            alert("Permissão necessária", "Permita que o Dan Hub instale atualizações e toque em Atualizar de novo.")
            return
        }
        val dlg = AlertDialog.Builder(this, android.R.style.Theme_DeviceDefault_Dialog_Alert)
            .setMessage("Baixando atualização…").setCancelable(false).show()
        thread {
            val r = runCatching { Updater.install(this, info) { p -> runOnUiThread { dlg.setMessage("Baixando atualização… $p%") } } }
            runOnUiThread {
                dlg.dismiss()
                r.onFailure { alert("Falha na atualização", it.message ?: "") }
            }
        }
    }

    private fun alert(title: String, msg: String) {
        if (isFinishing) return
        AlertDialog.Builder(this, android.R.style.Theme_DeviceDefault_Dialog_Alert)
            .setTitle(title).setMessage(msg).setPositiveButton("OK", null).show()
    }
}
