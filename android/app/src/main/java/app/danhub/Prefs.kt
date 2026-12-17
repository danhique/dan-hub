package app.danhub

import android.content.Context
import android.content.SharedPreferences
import java.util.UUID

/** Configuração persistente do app (Hub pareado, certificado fixado, token do agente). */
class Prefs(context: Context) {
    private val sp: SharedPreferences = context.getSharedPreferences("danhub", Context.MODE_PRIVATE)

    var hubUrl: String?
        get() = sp.getString("hub_url", null)
        set(v) = sp.edit().putString("hub_url", v).apply()

    /** Impressão digital SHA-256 do certificado do Hub ("AA:BB:..."), fixada no primeiro contato. */
    var fingerprint: String?
        get() = sp.getString("fingerprint", null)
        set(v) = sp.edit().putString("fingerprint", v).apply()

    var token: String?
        get() = sp.getString("token", null)
        set(v) = sp.edit().putString("token", v).apply()

    var agentEnabled: Boolean
        get() = sp.getBoolean("agent_enabled", false)
        set(v) = sp.edit().putBoolean("agent_enabled", v).apply()

    val agentId: String
        get() {
            var id = sp.getString("agent_id", null)
            if (id == null) {
                id = UUID.randomUUID().toString()
                sp.edit().putString("agent_id", id).apply()
            }
            return id
        }

    var lastUpdateCheck: Long
        get() = sp.getLong("last_update_check", 0L)
        set(v) = sp.edit().putLong("last_update_check", v).apply()

    val hasHub: Boolean get() = hubUrl != null && fingerprint != null
    val paired: Boolean get() = hasHub && token != null

    fun forgetHub() {
        sp.edit().remove("hub_url").remove("fingerprint").remove("token").putBoolean("agent_enabled", false).apply()
    }
}
