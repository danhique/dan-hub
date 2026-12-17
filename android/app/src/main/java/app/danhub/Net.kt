package app.danhub

import java.security.MessageDigest
import java.security.SecureRandom
import java.security.cert.CertificateException
import java.security.cert.X509Certificate
import java.util.concurrent.TimeUnit
import javax.net.ssl.SSLContext
import javax.net.ssl.TrustManager
import javax.net.ssl.X509TrustManager
import okhttp3.OkHttpClient

/**
 * Comunicação segura com o Hub.
 *
 * O Hub usa um certificado autoassinado (rede local, sem internet). Em vez de
 * aceitar qualquer certificado, o app FIXA a impressão digital SHA-256 vista no
 * primeiro contato (o usuário confere com a exibida no Hub). Depois disso, só
 * aquele certificado é aceito.
 */
object Net {
    fun fingerprint(der: ByteArray): String {
        val d = MessageDigest.getInstance("SHA-256").digest(der)
        return d.joinToString(":") { String.format("%02X", it) }
    }

    /** Aceita apenas o certificado cuja impressão digital é [pinned]. */
    class PinnedTrustManager(private val pinned: String) : X509TrustManager {
        override fun checkClientTrusted(chain: Array<out X509Certificate>?, authType: String?) {
            throw CertificateException("não usado")
        }

        override fun checkServerTrusted(chain: Array<out X509Certificate>?, authType: String?) {
            val leaf = chain?.firstOrNull() ?: throw CertificateException("Sem certificado")
            if (fingerprint(leaf.encoded) != pinned) {
                throw CertificateException("Certificado do Hub mudou — possível interceptação. Pareie de novo.")
            }
        }

        override fun getAcceptedIssuers(): Array<X509Certificate> = arrayOf()
    }

    /** Só para o PRIMEIRO contato: captura o certificado para o usuário conferir. */
    class CapturingTrustManager : X509TrustManager {
        @Volatile var seen: X509Certificate? = null
        override fun checkClientTrusted(chain: Array<out X509Certificate>?, authType: String?) {}
        override fun checkServerTrusted(chain: Array<out X509Certificate>?, authType: String?) {
            seen = chain?.firstOrNull()
        }
        override fun getAcceptedIssuers(): Array<X509Certificate> = arrayOf()
    }

    private fun build(tm: X509TrustManager, readTimeoutS: Long = 30): OkHttpClient {
        val ctx = SSLContext.getInstance("TLS")
        ctx.init(null, arrayOf<TrustManager>(tm), SecureRandom())
        return OkHttpClient.Builder()
            .sslSocketFactory(ctx.socketFactory, tm)
            .hostnameVerifier { _, _ -> true } // a identidade é garantida pela impressão digital fixada
            .connectTimeout(10, TimeUnit.SECONDS)
            .readTimeout(readTimeoutS, TimeUnit.SECONDS)
            .writeTimeout(60, TimeUnit.SECONDS)
            .pingInterval(20, TimeUnit.SECONDS)
            .build()
    }

    fun pinned(fp: String, readTimeoutS: Long = 30): OkHttpClient = build(PinnedTrustManager(fp), readTimeoutS)

    /** Conecta uma vez em [url] e devolve a impressão digital do certificado apresentado. */
    fun probeFingerprint(url: String): String {
        val tm = CapturingTrustManager()
        val client = build(tm, 10)
        val req = okhttp3.Request.Builder().url(url.trimEnd('/') + "/api/health").build()
        client.newCall(req).execute().use { resp ->
            if (!resp.isSuccessful) throw IllegalStateException("O endereço respondeu ${resp.code}")
            val body = resp.body?.string() ?: ""
            if (!body.contains("Dan Hub")) throw IllegalStateException("Esse endereço não é um Dan Hub")
        }
        val cert = tm.seen ?: throw IllegalStateException("O Hub não apresentou certificado")
        return fingerprint(cert.encoded)
    }
}
