package app.danhub

import android.app.Notification
import android.app.NotificationChannel
import android.app.NotificationManager
import android.app.PendingIntent
import android.app.Service
import android.content.Context
import android.content.Intent
import android.content.pm.ServiceInfo
import android.media.AudioManager
import android.net.Uri
import android.os.Build
import android.os.Handler
import android.os.IBinder
import android.os.Looper
import android.provider.Settings
import android.view.KeyEvent
import okhttp3.OkHttpClient
import okhttp3.Request
import okhttp3.Response
import okhttp3.WebSocket
import okhttp3.WebSocketListener
import okio.ByteString
import okio.ByteString.Companion.toByteString
import org.json.JSONArray
import org.json.JSONObject
import java.io.File
import java.io.FileOutputStream
import java.io.InputStream
import java.security.MessageDigest
import java.util.UUID
import java.util.concurrent.ConcurrentHashMap
import java.util.concurrent.Executors

/** Estado do agente, observado pelas telas. */
object AgentState {
    @Volatile var status: String = "desligado"
    @Volatile var connected: Boolean = false
    private val listeners = ArrayList<() -> Unit>()
    private val main = Handler(Looper.getMainLooper())

    fun set(s: String, ok: Boolean) {
        status = s; connected = ok
        main.post { synchronized(listeners) { listeners.toList() }.forEach { it() } }
    }

    fun listen(l: () -> Unit) = synchronized(listeners) { listeners.add(l) }
    fun unlisten(l: () -> Unit) = synchronized(listeners) { listeners.remove(l) }
}

/**
 * Agente Dan Hub no Android: mantém uma conexão segura com o Hub (serviço em
 * primeiro plano, com notificação fixa) e atende aos pedidos permitidos:
 * volume, mídia, receber/abrir arquivos, enviar arquivos, bateria e métricas.
 */
class AgentService : Service() {
    companion object {
        const val CH_AGENT = "agent"
        const val CH_FILES = "files"
        const val ACTION_UPLOAD = "app.danhub.UPLOAD"
        const val BIN_FILE: Byte = 1

        fun start(ctx: Context) {
            val i = Intent(ctx, AgentService::class.java)
            if (Build.VERSION.SDK_INT >= 26) ctx.startForegroundService(i) else ctx.startService(i)
        }

        fun stop(ctx: Context) {
            ctx.stopService(Intent(ctx, AgentService::class.java))
        }

        fun channels(ctx: Context) {
            if (Build.VERSION.SDK_INT >= 26) {
                val nm = ctx.getSystemService(NotificationManager::class.java)
                nm.createNotificationChannel(NotificationChannel(CH_AGENT, "Conexão com o Dan Hub", NotificationManager.IMPORTANCE_MIN))
                nm.createNotificationChannel(NotificationChannel(CH_FILES, "Arquivos e atualizações", NotificationManager.IMPORTANCE_HIGH))
            }
        }

        @Suppress("DEPRECATION")
        fun legacyBuilder(ctx: Context, priority: Int): Notification.Builder =
            Notification.Builder(ctx).setPriority(priority)

        fun pending(ctx: Context, req: Int, intent: Intent): PendingIntent {
            val flags = PendingIntent.FLAG_UPDATE_CURRENT or (if (Build.VERSION.SDK_INT >= 23) PendingIntent.FLAG_IMMUTABLE else 0)
            return PendingIntent.getActivity(ctx, req, intent, flags)
        }

        fun showNotice(ctx: Context, id: Int, title: String, text: String, tap: Intent? = null) {
            channels(ctx)
            val b = if (Build.VERSION.SDK_INT >= 26) Notification.Builder(ctx, CH_FILES) else
                legacyBuilder(ctx, Notification.PRIORITY_HIGH)
            b.setSmallIcon(android.R.drawable.stat_sys_download_done).setContentTitle(title).setContentText(text).setAutoCancel(true)
            if (tap != null) b.setContentIntent(pending(ctx, id, tap))
            try {
                (ctx.getSystemService(Context.NOTIFICATION_SERVICE) as NotificationManager).notify(id, b.build())
            } catch (_: SecurityException) {
            }
        }
    }

    private class Incoming(val tmp: File, val out: FileOutputStream, val name: String, val size: Long, val open: Boolean) {
        val sha: MessageDigest = MessageDigest.getInstance("SHA-256")
        var got = 0L
    }

    private data class Offer(val uri: Uri, val name: String, val size: Long)

    private lateinit var prefs: Prefs
    private lateinit var info: DeviceInfo
    private lateinit var store: FileStore
    private var client: OkHttpClient? = null
    private var ws: WebSocket? = null
    private val main = Handler(Looper.getMainLooper())
    private val io = Executors.newCachedThreadPool()
    private val incoming = ConcurrentHashMap<String, Incoming>()
    private val cancelled: MutableSet<String> = java.util.Collections.synchronizedSet(HashSet<String>())
    private val offers = ConcurrentHashMap<String, Offer>()
    private var backoffMs = 2000L
    private var stopping = false
    private val metricsTick = object : Runnable {
        override fun run() {
            val socket = ws
            if (socket != null && AgentState.connected) {
                io.execute {
                    try {
                        socket.send(JSONObject().put("type", "metrics").put("data", info.metrics()).toString())
                    } catch (_: Exception) {
                    }
                }
            }
            main.postDelayed(this, 10_000)
        }
    }
    private val updateTick = object : Runnable {
        override fun run() {
            io.execute { Updater.checkAndNotify(this@AgentService) }
            main.postDelayed(this, 6 * 3600 * 1000L)
        }
    }

    override fun onBind(intent: Intent?): IBinder? = null

    override fun onCreate() {
        super.onCreate()
        prefs = Prefs(this)
        info = DeviceInfo(this)
        store = FileStore(this)
        channels(this)
        val tap = pending(this, 1, Intent(this, MainActivity::class.java))
        val b = if (Build.VERSION.SDK_INT >= 26) Notification.Builder(this, CH_AGENT) else
            legacyBuilder(this, Notification.PRIORITY_MIN)
        val n = b.setSmallIcon(android.R.drawable.stat_notify_sync_noanim)
            .setContentTitle("Dan Hub conectado")
            .setContentText("Este aparelho pode receber arquivos e comandos do Dan Hub")
            .setContentIntent(tap).setOngoing(true).build()
        if (Build.VERSION.SDK_INT >= 29) startForeground(10, n, ServiceInfo.FOREGROUND_SERVICE_TYPE_DATA_SYNC)
        else startForeground(10, n)
    }

    override fun onStartCommand(intent: Intent?, flags: Int, startId: Int): Int {
        if (!prefs.paired || !prefs.agentEnabled) {
            AgentState.set("desligado", false)
            stopSelf()
            return START_NOT_STICKY
        }
        if (intent?.action == ACTION_UPLOAD) {
            @Suppress("DEPRECATION")
            val uris = intent.getParcelableArrayListExtra<Uri>("uris") ?: arrayListOf()
            uris.forEach { offer(it) }
        }
        if (ws == null) {
            connect()
            main.postDelayed(metricsTick, 10_000)
            main.postDelayed(updateTick, 60_000)
        }
        return START_STICKY
    }

    override fun onDestroy() {
        stopping = true
        main.removeCallbacksAndMessages(null)
        ws?.close(1000, "parado")
        ws = null
        AgentState.set("desligado", false)
        super.onDestroy()
    }

    // ------------------------------------------------------------------ conexão
    private fun connect() {
        val url = prefs.hubUrl ?: return
        val fp = prefs.fingerprint ?: return
        val c = client ?: Net.pinned(fp, 0).also { client = it }
        AgentState.set("conectando…", false)
        val wsUrl = url.replaceFirst("https://", "wss://").trimEnd('/') + "/api/agent/ws"
        ws = c.newWebSocket(Request.Builder().url(wsUrl).build(), Listener())
    }

    private fun reconnectLater() {
        ws = null
        if (stopping || !prefs.paired || !prefs.agentEnabled) return
        AgentState.set("sem conexão — tentando de novo", false)
        main.postDelayed({ if (ws == null && !stopping) connect() }, backoffMs)
        backoffMs = minOf(backoffMs * 2, 60_000)
    }

    private fun hello(): JSONObject = JSONObject()
        .put("type", "hello").put("mode", "auth")
        .put("agent_id", prefs.agentId).put("token", prefs.token)
        .put("hostname", info.name()).put("version", BuildConfig.VERSION_NAME)
        .put("platform", info.platform()).put("macs", JSONArray()).put("ips", info.ips())
        .put("policy", policy()).put("commands", JSONArray())

    private fun policy(): JSONObject {
        val canOverlay = Build.VERSION.SDK_INT < 29 || (Build.VERSION.SDK_INT >= 23 && Settings.canDrawOverlays(this))
        val feats = JSONObject()
            .put("volume", true).put("media", true).put("open_media", true).put("no_commands", true)
            .put("screen", false).put("screen_reason", "Captura da tela do Android (MediaProjection) prevista para a próxima fase.")
            .put("power_reason", "O Android não permite que apps desliguem o aparelho.")
            .put("remote_input", false)
            .put("remote_input_reason", "O Android só permite com serviço de acessibilidade (não recomendado).")
            .put("notifications", false).put("notifications_reason", "Espelhar notificações: próxima fase.")
            .put("open_media_direct", canOverlay)
        return JSONObject()
            .put("shared_folder", store.locationLabel()).put("allow_screen", false).put("allow_power", false)
            .put("allow_file_receive", true).put("allow_file_send", true).put("features", feats)
    }

    private fun send(o: JSONObject) {
        ws?.send(o.toString())
    }

    private inner class Listener : WebSocketListener() {
        override fun onOpen(webSocket: WebSocket, response: Response) {
            webSocket.send(hello().toString())
        }

        override fun onMessage(webSocket: WebSocket, text: String) {
            val m = try {
                JSONObject(text)
            } catch (_: Exception) {
                return
            }
            when (m.optString("type")) {
                "auth.ok" -> {
                    backoffMs = 2000
                    AgentState.set("conectado ao Dan Hub", true)
                    io.execute { try { webSocket.send(JSONObject().put("type", "metrics").put("data", info.metrics()).toString()) } catch (_: Exception) {} }
                }
                "auth.failed", "revoked" -> {
                    prefs.token = null
                    prefs.agentEnabled = false
                    AgentState.set("autorização removida no Hub — pareie de novo", false)
                    stopping = true
                    stopSelf()
                }
                "request" -> io.execute { handleRequest(m) }
                "file.begin" -> fileBegin(m)
                "file.end" -> fileEnd(m)
                "file.cancel" -> {
                    val id = m.optString("id")
                    cancelled.add(id)
                    incoming.remove(id)?.let { it.out.close(); it.tmp.delete() }
                }
                "file.fetch" -> io.execute { sendFile(m.optString("id"), m.optString("path")) }
                "file.accepted" -> {
                    val offer = offers.remove(m.optString("ref"))
                    if (offer != null) io.execute { sendUri(m.optString("id"), offer) }
                }
                "file.rejected" -> {
                    offers.remove(m.optString("ref"))
                    showNotice(this@AgentService, 30, "Envio recusado", m.optString("error"))
                }
                "screen.start" -> send(JSONObject().put("type", "screen.denied").put("id", m.optString("id"))
                    .put("reason", "Ainda não disponível no Android."))
            }
        }

        override fun onMessage(webSocket: WebSocket, bytes: ByteString) {
            if (bytes.size < 17 || bytes[0] != BIN_FILE) return
            val id = hex(bytes.substring(1, 17).toByteArray())
            val inc = incoming[id] ?: return
            val data = bytes.substring(17).toByteArray()
            inc.got += data.size
            if (inc.size > 0 && inc.got > inc.size) {
                incoming.remove(id); inc.out.close(); inc.tmp.delete()
                send(JSONObject().put("type", "file.error").put("id", id).put("error", "Tamanho excedido"))
                return
            }
            inc.out.write(data)
            inc.sha.update(data)
        }

        override fun onClosing(webSocket: WebSocket, code: Int, reason: String) {
            webSocket.close(1000, null)
        }

        override fun onClosed(webSocket: WebSocket, code: Int, reason: String) {
            if (ws === webSocket) main.post { reconnectLater() }
        }

        override fun onFailure(webSocket: WebSocket, t: Throwable, response: Response?) {
            if (ws === webSocket) {
                val msg = t.message ?: ""
                if (msg.contains("Certificado do Hub mudou")) {
                    AgentState.set("certificado do Hub mudou — pareie de novo", false)
                    stopping = true
                    return
                }
                main.post { reconnectLater() }
            }
        }
    }

    // ------------------------------------------------------------------ pedidos
    private fun handleRequest(m: JSONObject) {
        val reqId = m.optString("req_id")
        val p = m.optJSONObject("params") ?: JSONObject()
        try {
            val result: JSONObject = when (m.optString("action")) {
                "info" -> JSONObject().put("platform", info.platform()).put("policy", policy())
                "volume.get" -> volume()
                "volume.set" -> setVolume(p)
                "media" -> { media(p.optString("action")); JSONObject().put("ok", true) }
                "files.list" -> listFiles()
                "processes" -> throw IllegalStateException("O Android não permite listar processos de outros apps.")
                "power" -> throw IllegalStateException("O Android não permite que apps desliguem o aparelho.")
                "command.run" -> throw IllegalStateException("Comandos não são suportados no Android.")
                else -> throw IllegalStateException("Ação não suportada no Android: ${m.optString("action")}")
            }
            send(JSONObject().put("type", "response").put("req_id", reqId).put("ok", true).put("result", result))
        } catch (e: Exception) {
            send(JSONObject().put("type", "response").put("req_id", reqId).put("ok", false).put("error", e.message ?: "erro"))
        }
    }

    private val audio get() = getSystemService(Context.AUDIO_SERVICE) as AudioManager

    private fun volume(): JSONObject {
        val a = audio
        val max = a.getStreamMaxVolume(AudioManager.STREAM_MUSIC)
        val cur = a.getStreamVolume(AudioManager.STREAM_MUSIC)
        val muted = Build.VERSION.SDK_INT >= 23 && a.isStreamMute(AudioManager.STREAM_MUSIC)
        return JSONObject().put("level", if (max > 0) Math.round(cur * 100f / max) else 0).put("muted", muted)
    }

    private fun setVolume(p: JSONObject): JSONObject {
        val a = audio
        val max = a.getStreamMaxVolume(AudioManager.STREAM_MUSIC)
        var level: Int? = if (p.has("level") && !p.isNull("level")) p.getInt("level") else null
        if (p.has("delta") && !p.isNull("delta")) level = (volume().getInt("level") + p.getInt("delta")).coerceIn(0, 100)
        if (level != null) {
            a.setStreamVolume(AudioManager.STREAM_MUSIC, Math.round(level.coerceIn(0, 100) * max / 100f), AudioManager.FLAG_SHOW_UI)
        }
        if (p.has("mute") && !p.isNull("mute") && Build.VERSION.SDK_INT >= 23) {
            a.adjustStreamVolume(AudioManager.STREAM_MUSIC,
                if (p.getBoolean("mute")) AudioManager.ADJUST_MUTE else AudioManager.ADJUST_UNMUTE, AudioManager.FLAG_SHOW_UI)
        }
        return volume()
    }

    private fun media(action: String) {
        val code = when (action) {
            "play_pause" -> KeyEvent.KEYCODE_MEDIA_PLAY_PAUSE
            "next" -> KeyEvent.KEYCODE_MEDIA_NEXT
            "prev" -> KeyEvent.KEYCODE_MEDIA_PREVIOUS
            "stop" -> KeyEvent.KEYCODE_MEDIA_STOP
            "rewind" -> KeyEvent.KEYCODE_MEDIA_REWIND
            "forward" -> KeyEvent.KEYCODE_MEDIA_FAST_FORWARD
            else -> throw IllegalStateException("Ação de mídia inválida")
        }
        audio.dispatchMediaKeyEvent(KeyEvent(KeyEvent.ACTION_DOWN, code))
        audio.dispatchMediaKeyEvent(KeyEvent(KeyEvent.ACTION_UP, code))
    }

    private fun listFiles(): JSONObject {
        val items = JSONArray()
        store.list().forEach {
            items.put(JSONObject().put("name", it.name).put("path", it.name).put("is_dir", false)
                .put("size", it.size).put("modified", it.modified / 1000.0))
        }
        return JSONObject().put("root", store.locationLabel()).put("path", "").put("items", items)
    }

    // ------------------------------------------------------------------ arquivos: Hub → aparelho
    private fun fileBegin(m: JSONObject) {
        val id = m.optString("id")
        val name = m.optString("name", "arquivo").replace(Regex("[\\\\/:*?\"<>|]"), "_").trim('.', ' ').ifEmpty { "arquivo" }
        val tmp = File(cacheDir, ".danhub-part-$id")
        incoming[id] = Incoming(tmp, FileOutputStream(tmp), name, m.optLong("size"), m.optBoolean("open"))
    }

    private fun fileEnd(m: JSONObject) {
        val id = m.optString("id")
        val inc = incoming.remove(id) ?: return
        inc.out.close()
        val digest = hex(inc.sha.digest())
        val expected = m.optString("sha256")
        if (expected.isNotEmpty() && !expected.equals(digest, ignoreCase = true)) {
            inc.tmp.delete()
            send(JSONObject().put("type", "file.error").put("id", id).put("error", "Arquivo corrompido (hash não confere)"))
            return
        }
        io.execute {
            try {
                val uri = store.publish(inc.tmp, inc.name)
                send(JSONObject().put("type", "file.saved").put("id", id).put("path", store.locationLabel() + "/" + inc.name))
                val viewer = Intent(this, PlayerActivity::class.java).setData(uri).putExtra("name", inc.name)
                    .addFlags(Intent.FLAG_ACTIVITY_NEW_TASK)
                if (inc.open) openNow(viewer, inc.name)
                else showNotice(this, 20 + (id.hashCode() and 0xff), "Arquivo recebido", inc.name, viewer)
            } catch (e: Exception) {
                send(JSONObject().put("type", "file.error").put("id", id).put("error", e.message ?: "falha ao salvar"))
            }
        }
    }

    /** Abre na tela. Android 10+ exige "Sobrepor a outros apps"; sem ela, mostra notificação. */
    private fun openNow(viewer: Intent, name: String) {
        val allowed = Build.VERSION.SDK_INT < 29 || Settings.canDrawOverlays(this)
        if (allowed) {
            try {
                startActivity(viewer)
                return
            } catch (_: Exception) {
            }
        }
        showNotice(this, 21, "Toque para abrir", name, viewer)
    }

    // ------------------------------------------------------------------ arquivos: aparelho → Hub
    private fun sendFile(id: String, path: String) {
        val opened = store.open(path.substringAfterLast('/'))
        if (opened == null) {
            send(JSONObject().put("type", "file.error").put("id", id).put("error", "Arquivo não encontrado no aparelho"))
            return
        }
        stream(id, path.substringAfterLast('/'), opened.first, opened.second)
    }

    private fun offer(uri: Uri) {
        var name = "arquivo"
        var size = -1L
        try {
            contentResolver.query(uri, null, null, null, null)?.use { c ->
                if (c.moveToFirst()) {
                    val ni = c.getColumnIndex(android.provider.OpenableColumns.DISPLAY_NAME)
                    val si = c.getColumnIndex(android.provider.OpenableColumns.SIZE)
                    if (ni >= 0) name = c.getString(ni) ?: name
                    if (si >= 0 && !c.isNull(si)) size = c.getLong(si)
                }
            }
        } catch (_: Exception) {
        }
        if (uri.scheme == "file") name = uri.lastPathSegment ?: name
        val ref = UUID.randomUUID().toString()
        offers[ref] = Offer(uri, name, size)
        val msg = JSONObject().put("type", "file.offer").put("ref", ref).put("name", name).put("size", maxOf(size, 0))
        sendWhenConnected(msg, 30)
    }

    private fun sendWhenConnected(msg: JSONObject, tries: Int) {
        if (AgentState.connected) send(msg)
        else if (tries > 0) main.postDelayed({ sendWhenConnected(msg, tries - 1) }, 2000)
        else showNotice(this, 32, "Envio não realizado", "Sem conexão com o Dan Hub.")
    }

    private fun sendUri(id: String, o: Offer) {
        val input = try {
            contentResolver.openInputStream(o.uri)
        } catch (_: Exception) {
            null
        }
        if (input == null) {
            send(JSONObject().put("type", "file.error").put("id", id).put("error", "Não foi possível ler o arquivo"))
            return
        }
        stream(id, o.name, input, o.size)
        showNotice(this, 31, "Enviado ao Dan Hub", o.name)
    }

    private fun stream(id: String, name: String, input: InputStream, size: Long) {
        val socket = ws ?: return
        val header = byteArrayOf(BIN_FILE) + unhex(id)
        val sha = MessageDigest.getInstance("SHA-256")
        try {
            send(JSONObject().put("type", "file.begin").put("id", id).put("name", name).put("size", maxOf(size, 0)))
            val buf = ByteArray(256 * 1024)
            input.use { inp ->
                while (true) {
                    if (cancelled.remove(id)) return
                    val n = inp.read(buf)
                    if (n < 0) break
                    sha.update(buf, 0, n)
                    // controle de fluxo simples: não deixa a fila do WebSocket crescer demais
                    while (socket.queueSize() > 4L * 1024 * 1024) Thread.sleep(20)
                    socket.send((header + buf.copyOf(n)).toByteString())
                }
            }
            send(JSONObject().put("type", "file.end").put("id", id).put("sha256", hex(sha.digest())))
        } catch (e: Exception) {
            send(JSONObject().put("type", "file.error").put("id", id).put("error", e.message ?: "falha"))
        }
    }

    private fun hex(b: ByteArray): String = b.joinToString("") { String.format("%02x", it) }

    private fun unhex(s: String): ByteArray {
        val clean = s.replace("-", "")
        return ByteArray(clean.length / 2) { clean.substring(it * 2, it * 2 + 2).toInt(16).toByte() }
    }
}
