package app.danhub

import android.app.Activity
import android.app.PendingIntent
import android.content.BroadcastReceiver
import android.content.Context
import android.content.Intent
import android.content.pm.PackageInstaller
import android.net.Uri
import android.os.Build
import android.provider.Settings
import okhttp3.Request
import org.json.JSONObject
import java.security.MessageDigest

/**
 * Atualização do app pelo próprio Hub (sem internet nos aparelhos):
 * o instalador do Windows traz o APK mais novo; o app compara a versão e
 * instala via PackageInstaller. O Android sempre pede a confirmação do usuário.
 */
object Updater {
    data class Info(val version: String, val code: Int, val sha256: String, val size: Long)

    fun fetch(ctx: Context): Info? {
        val prefs = Prefs(ctx)
        val url = prefs.hubUrl ?: return null
        val fp = prefs.fingerprint ?: return null
        return try {
            val req = Request.Builder().url(url.trimEnd('/') + "/api/app/info").build()
            Net.pinned(fp).newCall(req).execute().use { r ->
                if (!r.isSuccessful) return null
                val a = JSONObject(r.body?.string() ?: "{}").optJSONObject("android") ?: return null
                Info(a.optString("version"), a.optInt("version_code"), a.optString("sha256"), a.optLong("size"))
            }
        } catch (_: Exception) {
            null
        }
    }

    fun available(ctx: Context): Info? {
        val i = fetch(ctx) ?: return null
        return if (i.code > BuildConfig.VERSION_CODE) i else null
    }

    fun checkAndNotify(ctx: Context) {
        val i = available(ctx) ?: return
        AgentService.showNotice(ctx, 40, "Atualização do Dan Hub disponível",
            "Versão ${i.version} — toque para instalar",
            Intent(ctx, MainActivity::class.java).putExtra("update", true))
    }

    /** Em Android 8+, o usuário precisa permitir "instalar apps desconhecidos" para o Dan Hub. */
    fun ensurePermission(a: Activity): Boolean {
        if (Build.VERSION.SDK_INT >= 26 && !a.packageManager.canRequestPackageInstalls()) {
            a.startActivity(Intent(Settings.ACTION_MANAGE_UNKNOWN_APP_SOURCES, Uri.parse("package:" + a.packageName)))
            return false
        }
        return true
    }

    /** Baixa o APK do Hub direto para uma sessão do PackageInstaller e pede a instalação. */
    fun install(ctx: Context, info: Info, progress: (Int) -> Unit) {
        val prefs = Prefs(ctx)
        val url = prefs.hubUrl!!.trimEnd('/') + "/app/DanHub.apk"
        val installer = ctx.packageManager.packageInstaller
        val params = PackageInstaller.SessionParams(PackageInstaller.SessionParams.MODE_FULL_INSTALL)
        val sid = installer.createSession(params)
        val session = installer.openSession(sid)
        try {
            val sha = MessageDigest.getInstance("SHA-256")
            Net.pinned(prefs.fingerprint!!, 120).newCall(Request.Builder().url(url).build()).execute().use { r ->
                if (!r.isSuccessful) throw IllegalStateException("O Hub respondeu ${r.code}")
                val body = r.body ?: throw IllegalStateException("Resposta vazia")
                val total = if (info.size > 0) info.size else body.contentLength()
                session.openWrite("danhub.apk", 0, if (total > 0) total else -1).use { out ->
                    val buf = ByteArray(256 * 1024)
                    var done = 0L
                    body.byteStream().use { inp ->
                        while (true) {
                            val n = inp.read(buf)
                            if (n < 0) break
                            out.write(buf, 0, n)
                            sha.update(buf, 0, n)
                            done += n
                            if (total > 0) progress((done * 100 / total).toInt())
                        }
                    }
                    session.fsync(out)
                }
            }
            val digest = sha.digest().joinToString("") { String.format("%02x", it) }
            if (info.sha256.isNotEmpty() && !digest.equals(info.sha256, ignoreCase = true)) {
                throw IllegalStateException("O arquivo baixado não confere (SHA-256). Atualização cancelada.")
            }
            var flags = PendingIntent.FLAG_UPDATE_CURRENT
            if (Build.VERSION.SDK_INT >= 31) flags = flags or PendingIntent.FLAG_MUTABLE
            val pi = PendingIntent.getBroadcast(ctx, sid, Intent(ctx, InstallReceiver::class.java), flags)
            session.commit(pi.intentSender)
            session.close()
        } catch (e: Exception) {
            session.abandon()
            throw e
        }
    }
}

/** Recebe o resultado do PackageInstaller e abre a tela de confirmação do Android. */
class InstallReceiver : BroadcastReceiver() {
    override fun onReceive(context: Context, intent: Intent) {
        when (intent.getIntExtra(PackageInstaller.EXTRA_STATUS, -999)) {
            PackageInstaller.STATUS_PENDING_USER_ACTION -> {
                @Suppress("DEPRECATION")
                val confirm = intent.getParcelableExtra<Intent>(Intent.EXTRA_INTENT)
                if (confirm != null) context.startActivity(confirm.addFlags(Intent.FLAG_ACTIVITY_NEW_TASK))
            }
            PackageInstaller.STATUS_SUCCESS -> {}
            else -> AgentService.showNotice(context, 41, "Atualização não instalada",
                intent.getStringExtra(PackageInstaller.EXTRA_STATUS_MESSAGE) ?: "Tente de novo pelo app.")
        }
    }
}

/** Religa o agente quando o aparelho liga (essencial na TV Box) ou o app é atualizado. */
class BootReceiver : BroadcastReceiver() {
    override fun onReceive(context: Context, intent: Intent) {
        val p = Prefs(context)
        if (p.paired && p.agentEnabled) {
            try {
                AgentService.start(context)
            } catch (_: Exception) {
            }
        }
    }
}
