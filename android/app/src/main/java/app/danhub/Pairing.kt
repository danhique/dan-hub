package app.danhub

import android.content.Context
import android.os.Handler
import android.os.Looper
import okhttp3.Request
import okhttp3.Response
import okhttp3.WebSocket
import okhttp3.WebSocketListener
import org.json.JSONArray
import org.json.JSONObject

/**
 * Pareamento do agente: o Hub gera um código de 6 dígitos, que aparece NESTE
 * aparelho; o administrador digita esse código no Dan Hub para autorizar.
 */
class Pairing(
    private val ctx: Context,
    private val onCode: (String) -> Unit,
    private val onDone: (Boolean, String?) -> Unit,
) {
    private val main = Handler(Looper.getMainLooper())
    private var ws: WebSocket? = null
    @Volatile private var finished = false

    fun start() {
        val prefs = Prefs(ctx)
        val info = DeviceInfo(ctx)
        val url = prefs.hubUrl!!.replaceFirst("https://", "wss://").trimEnd('/') + "/api/agent/ws"
        val client = Net.pinned(prefs.fingerprint!!, 0)
        ws = client.newWebSocket(Request.Builder().url(url).build(), object : WebSocketListener() {
            override fun onOpen(webSocket: WebSocket, response: Response) {
                val hello = JSONObject().put("type", "hello").put("mode", "pair").put("agent_id", prefs.agentId)
                    .put("hostname", info.name()).put("version", BuildConfig.VERSION_NAME)
                    .put("platform", info.platform()).put("macs", JSONArray()).put("ips", info.ips())
                webSocket.send(hello.toString())
            }

            override fun onMessage(webSocket: WebSocket, text: String) {
                val m = JSONObject(text)
                when (m.optString("type")) {
                    "pair.code" -> main.post { onCode(m.optString("code")) }
                    "pair.approved" -> {
                        prefs.token = m.optString("token")
                        prefs.agentEnabled = true
                        finish(true, null)
                        webSocket.close(1000, null)
                    }
                    "pair.rejected" -> {
                        finish(false, "Pareamento recusado ou expirado.")
                        webSocket.close(1000, null)
                    }
                }
            }

            override fun onFailure(webSocket: WebSocket, t: Throwable, response: Response?) {
                finish(false, t.message ?: "Falha de conexão")
            }

            override fun onClosed(webSocket: WebSocket, code: Int, reason: String) {
                finish(false, "Conexão encerrada.")
            }
        })
    }

    private fun finish(ok: Boolean, err: String?) {
        if (finished) return
        finished = true
        main.post { onDone(ok, err) }
    }

    fun cancel() {
        finished = true
        ws?.cancel()
    }
}
